"""
Call orchestrator that coordinates between Twilio and OpenAI.
"""
import asyncio
import json
from datetime import datetime
from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update

from app.models import Call, TranscriptEntry, CallStatus
from app.twilio_handler import TwilioCallManager, MediaStreamHandler
from app.ai_agent import RealtimeAIAgent, SummaryGenerator


class CallOrchestrator:
    """
    Orchestrates the entire phone call process:
    1. Initiates the call via Twilio
    2. Connects to OpenAI Realtime API
    3. Bridges audio between the two
    4. Handles AI decisions (key presses, speech)
    5. Records and summarizes the call
    """
    
    def __init__(self, db_session: AsyncSession, webhook_base_url: str):
        self.db_session = db_session
        self.webhook_base_url = webhook_base_url
        self.twilio_manager = TwilioCallManager()
        self.summary_generator = SummaryGenerator()
        self.active_sessions = {}
        
    async def start_call(self, call_id: int, phone_number: str, goal: str) -> dict:
        """
        Start a new AI-assisted phone call.
        
        Args:
            call_id: Database ID of the call record
            phone_number: Number to dial
            goal: User's goal for the call
            
        Returns:
            dict with call status
        """
        # Update call status
        await self._update_call_status(call_id, CallStatus.DIALING)
        
        # Create the AI agent
        ai_agent = RealtimeAIAgent(
            goal=goal,
            on_response=lambda t, d: self._handle_ai_response(call_id, t, d),
            on_action=lambda a, d: self._handle_ai_action(call_id, a, d),
            on_transcript=lambda s, t: self._handle_transcript(call_id, s, t)
        )
        
        # Store session data
        self.active_sessions[call_id] = {
            "ai_agent": ai_agent,
            "media_handler": None,
            "call_sid": None,
            "websocket": None,
            "goal": goal
        }
        
        # Connect AI agent to OpenAI
        await ai_agent.connect()
        
        # Initiate the Twilio call
        result = await self.twilio_manager.initiate_call(
            to_number=phone_number,
            call_id=call_id,
            webhook_base_url=self.webhook_base_url
        )
        
        if result["success"]:
            self.active_sessions[call_id]["call_sid"] = result["call_sid"]
            
            # Update database
            await self._update_call_record(call_id, {
                "call_sid": result["call_sid"],
                "started_at": datetime.utcnow(),
                "status": CallStatus.IN_PROGRESS.value
            })
            
            return {"success": True, "call_sid": result["call_sid"]}
        else:
            await self._update_call_status(call_id, CallStatus.FAILED, result.get("error"))
            return {"success": False, "error": result.get("error")}
            
    async def handle_media_stream(self, call_id: int, websocket):
        """
        Handle the WebSocket media stream for a call.
        
        This is called when Twilio connects the media stream.
        """
        session = self.active_sessions.get(call_id)
        if not session:
            return
            
        # Create media handler
        media_handler = MediaStreamHandler(
            call_id=call_id,
            on_audio_received=lambda audio: self._forward_audio_to_ai(call_id, audio),
            on_call_ended=lambda: self._handle_call_ended(call_id)
        )
        
        session["media_handler"] = media_handler
        session["websocket"] = websocket
        
        # Update status
        await self._update_call_status(call_id, CallStatus.NAVIGATING_IVR)
        
        try:
            async for message in websocket:
                if isinstance(message, str):
                    response = await media_handler.handle_message(message)
                    if response:
                        await websocket.send_text(response)
        except Exception as e:
            print(f"Media stream error: {e}")
        finally:
            await self._handle_call_ended(call_id)
            
    async def _forward_audio_to_ai(self, call_id: int, audio_data: bytes):
        """Forward audio from Twilio to the AI agent."""
        session = self.active_sessions.get(call_id)
        if session and session["ai_agent"]:
            await session["ai_agent"].send_audio(audio_data)
            
    async def _handle_ai_response(self, call_id: int, response_type: str, data):
        """Handle responses from the AI agent."""
        session = self.active_sessions.get(call_id)
        if not session:
            return
            
        if response_type == "audio" and session["websocket"] and session["media_handler"]:
            # Send AI audio to the call
            message = session["media_handler"].create_audio_message(data)
            await session["websocket"].send_text(message)
            
    async def _handle_ai_action(self, call_id: int, action_type: str, data: dict):
        """Handle actions requested by the AI agent."""
        session = self.active_sessions.get(call_id)
        if not session:
            return
            
        if action_type == "press_key":
            # Send DTMF tone
            key = data.get("key")
            reason = data.get("reason", "")
            
            print(f"AI pressing key '{key}': {reason}")
            
            if session["call_sid"]:
                await self.twilio_manager.send_dtmf(session["call_sid"], key)
                
            # Log the action
            await self._add_transcript_entry(
                call_id, "system", f"Pressed key {key}", f"pressed_{key}"
            )
            
        elif action_type == "end_call":
            # End the call
            reason = data.get("reason", "")
            goal_achieved = data.get("goal_achieved", False)
            summary = data.get("summary", "")
            
            print(f"AI ending call: {reason}")
            
            if session["call_sid"]:
                await self.twilio_manager.end_call(session["call_sid"])
                
            # Update outcome
            outcome = "success" if goal_achieved else "failed"
            await self._update_call_record(call_id, {
                "outcome": outcome,
                "ai_summary": summary
            })
            
    async def _handle_transcript(self, call_id: int, speaker: str, text: str):
        """Handle transcript entries from the AI."""
        await self._add_transcript_entry(call_id, speaker, text)
        
        # Detect if we've reached a human
        session = self.active_sessions.get(call_id)
        if session:
            # Simple heuristic: if the caller is speaking naturally (not menu options)
            if speaker == "caller" and len(text) > 50 and not any(
                phrase in text.lower() for phrase in ["press", "option", "menu", "dial"]
            ):
                await self._update_call_status(call_id, CallStatus.SPEAKING_TO_HUMAN)
                
    async def _handle_call_ended(self, call_id: int):
        """Handle call completion."""
        session = self.active_sessions.get(call_id)
        if not session:
            return
            
        # Get AI agent data
        ai_agent = session.get("ai_agent")
        if ai_agent:
            transcript = ai_agent.get_transcript()
            navigation_log = ai_agent.get_navigation_log()
            
            # Generate summary
            call = await self._get_call(call_id)
            if call:
                summary_data = await self.summary_generator.generate_summary(
                    goal=session["goal"],
                    transcript=transcript,
                    navigation_log=navigation_log,
                    outcome=call.outcome or "unknown"
                )
                
                # Update call record with final data
                await self._update_call_record(call_id, {
                    "status": CallStatus.COMPLETED.value,
                    "ended_at": datetime.utcnow(),
                    "full_transcript": json.dumps(transcript),
                    "ivr_navigation_log": json.dumps(navigation_log),
                    "ai_summary": json.dumps(summary_data)
                })
                
            # Disconnect AI agent
            await ai_agent.disconnect()
            
        # Clean up session
        del self.active_sessions[call_id]
        
    async def _update_call_status(
        self, call_id: int, status: CallStatus, error: str = None
    ):
        """Update the status of a call."""
        data = {"status": status.value}
        if error:
            data["error_message"] = error
        await self._update_call_record(call_id, data)
        
    async def _update_call_record(self, call_id: int, data: dict):
        """Update a call record in the database."""
        stmt = update(Call).where(Call.id == call_id).values(**data)
        await self.db_session.execute(stmt)
        await self.db_session.commit()
        
    async def _get_call(self, call_id: int) -> Optional[Call]:
        """Get a call record from the database."""
        result = await self.db_session.execute(
            select(Call).where(Call.id == call_id)
        )
        return result.scalar_one_or_none()
        
    async def _add_transcript_entry(
        self, call_id: int, speaker: str, content: str, action: str = None
    ):
        """Add a transcript entry to the database."""
        entry = TranscriptEntry(
            call_id=call_id,
            speaker=speaker,
            content=content,
            action_taken=action
        )
        self.db_session.add(entry)
        await self.db_session.commit()
        
    async def handle_recording_callback(self, call_id: int, recording_data: dict):
        """Handle recording completion callback from Twilio."""
        recording_sid = recording_data.get("RecordingSid")
        recording_url = recording_data.get("RecordingUrl")
        
        if recording_sid and recording_url:
            await self._update_call_record(call_id, {
                "recording_sid": recording_sid,
                "recording_url": recording_url
            })

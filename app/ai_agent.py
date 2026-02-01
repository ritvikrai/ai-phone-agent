"""
OpenAI Realtime API integration for voice processing and AI decision making.
"""
import json
import asyncio
import base64
import websockets
from typing import Callable, Optional
from openai import AsyncOpenAI
from app.config import get_settings

settings = get_settings()


class RealtimeAIAgent:
    """
    AI Agent that uses OpenAI's Realtime API to:
    1. Listen to audio from phone calls
    2. Understand IVR menus
    3. Make decisions about which keys to press
    4. Speak to humans when connected
    """
    
    REALTIME_API_URL = "wss://api.openai.com/v1/realtime?model=gpt-4o-realtime-preview-2024-12-17"
    
    def __init__(
        self,
        goal: str,
        on_response: Optional[Callable] = None,
        on_action: Optional[Callable] = None,
        on_transcript: Optional[Callable] = None,
    ):
        self.goal = goal
        self.on_response = on_response
        self.on_action = on_action
        self.on_transcript = on_transcript
        self.ws = None
        self.client = AsyncOpenAI(api_key=settings.openai_api_key)
        self.conversation_history = []
        self.current_state = "listening"
        self.ivr_navigation_log = []
        
    def _get_system_prompt(self) -> str:
        """Generate the system prompt for the AI agent."""
        return f"""You are an AI phone agent making a call on behalf of a user. Your goal is:

"{self.goal}"

You are currently on a phone call. Follow these instructions carefully:

1. **IVR NAVIGATION**: When you hear an automated menu (IVR system):
   - Listen carefully to all options
   - Identify which option best matches your goal
   - When you need to press a key, respond with: ACTION:PRESS:[digit]
   - Example: If you hear "Press 1 for billing, Press 2 for services", and your goal relates to services, respond: ACTION:PRESS:2
   - If you need to wait for options, respond: ACTION:WAIT

2. **SPEAKING TO HUMANS**: When connected to a human:
   - Be polite and professional
   - Clearly explain your purpose (the user's goal)
   - Ask relevant questions to achieve the goal
   - Gather all necessary information

3. **RESPONSE FORMAT**:
   - For IVR actions: ACTION:PRESS:[digit] or ACTION:WAIT
   - For speech (to humans): SPEAK:[your message]
   - For observations: OBSERVE:[what you heard]

4. **STATE TRACKING**:
   - Keep track of what options you've heard
   - Remember what information you've gathered
   - Note any reference numbers or important details

Be efficient, polite, and focused on achieving the goal. If you're unsure, ask clarifying questions when speaking to a human."""

    async def connect(self):
        """Establish WebSocket connection to OpenAI Realtime API."""
        headers = {
            "Authorization": f"Bearer {settings.openai_api_key}",
            "OpenAI-Beta": "realtime=v1"
        }
        
        self.ws = await websockets.connect(
            self.REALTIME_API_URL,
            extra_headers=headers
        )
        
        # Configure the session
        await self._configure_session()
        
        # Start listening for responses
        asyncio.create_task(self._listen_for_responses())
        
    async def _configure_session(self):
        """Configure the realtime session with our requirements."""
        session_config = {
            "type": "session.update",
            "session": {
                "modalities": ["text", "audio"],
                "instructions": self._get_system_prompt(),
                "voice": "alloy",
                "input_audio_format": "pcm16",
                "output_audio_format": "pcm16",
                "input_audio_transcription": {
                    "model": "whisper-1"
                },
                "turn_detection": {
                    "type": "server_vad",
                    "threshold": 0.5,
                    "prefix_padding_ms": 300,
                    "silence_duration_ms": 500
                },
                "tools": [
                    {
                        "type": "function",
                        "name": "press_phone_key",
                        "description": "Press a key on the phone keypad to navigate IVR menu",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "key": {
                                    "type": "string",
                                    "description": "The key to press (0-9, *, #)"
                                },
                                "reason": {
                                    "type": "string",
                                    "description": "Why this key is being pressed"
                                }
                            },
                            "required": ["key", "reason"]
                        }
                    },
                    {
                        "type": "function",
                        "name": "end_call",
                        "description": "End the phone call when the goal is achieved or cannot be achieved",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "reason": {
                                    "type": "string",
                                    "description": "Why the call is being ended"
                                },
                                "goal_achieved": {
                                    "type": "boolean",
                                    "description": "Whether the goal was achieved"
                                },
                                "summary": {
                                    "type": "string",
                                    "description": "Summary of what was accomplished"
                                }
                            },
                            "required": ["reason", "goal_achieved", "summary"]
                        }
                    }
                ]
            }
        }
        
        await self.ws.send(json.dumps(session_config))
        
    async def _listen_for_responses(self):
        """Listen for responses from the Realtime API."""
        try:
            async for message in self.ws:
                data = json.loads(message)
                await self._handle_realtime_event(data)
        except websockets.exceptions.ConnectionClosed:
            pass
            
    async def _handle_realtime_event(self, event: dict):
        """Handle events from the Realtime API."""
        event_type = event.get("type", "")
        
        if event_type == "response.audio.delta":
            # Audio response from AI - forward to Twilio
            if self.on_response:
                audio_data = base64.b64decode(event.get("delta", ""))
                await self.on_response("audio", audio_data)
                
        elif event_type == "response.audio_transcript.delta":
            # AI's spoken words transcribed
            transcript = event.get("delta", "")
            self.conversation_history.append({"speaker": "ai", "text": transcript})
            if self.on_transcript:
                await self.on_transcript("ai", transcript)
                
        elif event_type == "input_audio_buffer.transcription.completed":
            # Transcription of what was heard on the call
            transcript = event.get("transcript", "")
            self.conversation_history.append({"speaker": "caller", "text": transcript})
            if self.on_transcript:
                await self.on_transcript("caller", transcript)
                
        elif event_type == "response.function_call_arguments.done":
            # AI wants to take an action (press key, end call)
            await self._handle_function_call(event)
            
        elif event_type == "error":
            error = event.get("error", {})
            print(f"Realtime API Error: {error}")
            
    async def _handle_function_call(self, event: dict):
        """Handle function calls from the AI."""
        function_name = event.get("name", "")
        arguments = json.loads(event.get("arguments", "{}"))
        call_id = event.get("call_id", "")
        
        if function_name == "press_phone_key":
            key = arguments.get("key")
            reason = arguments.get("reason", "")
            
            self.ivr_navigation_log.append({
                "action": "press_key",
                "key": key,
                "reason": reason
            })
            
            if self.on_action:
                await self.on_action("press_key", {"key": key, "reason": reason})
                
            # Send function result back
            await self._send_function_result(call_id, {"success": True})
            
        elif function_name == "end_call":
            reason = arguments.get("reason", "")
            goal_achieved = arguments.get("goal_achieved", False)
            summary = arguments.get("summary", "")
            
            if self.on_action:
                await self.on_action("end_call", {
                    "reason": reason,
                    "goal_achieved": goal_achieved,
                    "summary": summary
                })
                
    async def _send_function_result(self, call_id: str, result: dict):
        """Send function call result back to the API."""
        message = {
            "type": "conversation.item.create",
            "item": {
                "type": "function_call_output",
                "call_id": call_id,
                "output": json.dumps(result)
            }
        }
        await self.ws.send(json.dumps(message))
        
        # Trigger response generation
        await self.ws.send(json.dumps({"type": "response.create"}))
        
    async def send_audio(self, audio_data: bytes):
        """Send audio data from the phone call to the AI."""
        if self.ws:
            message = {
                "type": "input_audio_buffer.append",
                "audio": base64.b64encode(audio_data).decode()
            }
            await self.ws.send(json.dumps(message))
            
    async def send_text(self, text: str):
        """Send text input to the AI (for testing or text-based input)."""
        if self.ws:
            message = {
                "type": "conversation.item.create",
                "item": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": text}]
                }
            }
            await self.ws.send(json.dumps(message))
            await self.ws.send(json.dumps({"type": "response.create"}))
            
    async def disconnect(self):
        """Close the WebSocket connection."""
        if self.ws:
            await self.ws.close()
            
    def get_transcript(self) -> list:
        """Get the full conversation transcript."""
        return self.conversation_history
        
    def get_navigation_log(self) -> list:
        """Get the IVR navigation log."""
        return self.ivr_navigation_log


class SummaryGenerator:
    """Generate summaries of phone calls using GPT-4."""
    
    def __init__(self):
        self.client = AsyncOpenAI(api_key=settings.openai_api_key)
        
    async def generate_summary(
        self,
        goal: str,
        transcript: list,
        navigation_log: list,
        outcome: str
    ) -> dict:
        """Generate a comprehensive summary of the phone call."""
        
        transcript_text = "\n".join([
            f"{entry['speaker'].upper()}: {entry['text']}"
            for entry in transcript
        ])
        
        navigation_text = "\n".join([
            f"- Pressed '{entry['key']}': {entry['reason']}"
            for entry in navigation_log
        ])
        
        prompt = f"""Analyze this phone call and provide a structured summary.

GOAL: {goal}

IVR NAVIGATION:
{navigation_text if navigation_text else "No IVR navigation recorded"}

TRANSCRIPT:
{transcript_text if transcript_text else "No transcript available"}

OUTCOME: {outcome}

Please provide:
1. A brief summary (2-3 sentences)
2. Key information gathered
3. Action items or next steps (if any)
4. Overall success rating (1-5)

Format your response as JSON with keys: summary, key_info, action_items, success_rating"""

        response = await self.client.chat.completions.create(
            model="gpt-4-turbo-preview",
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"}
        )
        
        return json.loads(response.choices[0].message.content)

"""
Twilio Voice API integration for making and managing phone calls.
"""
import asyncio
import json
from typing import Optional, Callable
from twilio.rest import Client
from twilio.twiml.voice_response import VoiceResponse, Connect, Stream
from app.config import get_settings

settings = get_settings()


class TwilioCallManager:
    """
    Manages Twilio voice calls including:
    - Initiating outbound calls
    - Handling call events
    - Streaming audio bidirectionally
    - Managing recordings
    """
    
    def __init__(self):
        self.client = Client(settings.twilio_account_sid, settings.twilio_auth_token)
        self.active_calls = {}
        
    async def initiate_call(
        self,
        to_number: str,
        call_id: int,
        webhook_base_url: str
    ) -> dict:
        """
        Initiate an outbound call with media streaming.
        
        Args:
            to_number: Phone number to call
            call_id: Internal call ID for tracking
            webhook_base_url: Base URL for webhooks
            
        Returns:
            dict with call_sid and status
        """
        try:
            call = self.client.calls.create(
                to=to_number,
                from_=settings.twilio_phone_number,
                url=f"{webhook_base_url}/twilio/voice/{call_id}",
                status_callback=f"{webhook_base_url}/twilio/status/{call_id}",
                status_callback_event=["initiated", "ringing", "answered", "completed"],
                record=True,
                recording_status_callback=f"{webhook_base_url}/twilio/recording/{call_id}",
            )
            
            self.active_calls[call.sid] = {
                "call_id": call_id,
                "status": "initiated",
                "to_number": to_number
            }
            
            return {
                "success": True,
                "call_sid": call.sid,
                "status": call.status
            }
            
        except Exception as e:
            return {
                "success": False,
                "error": str(e)
            }
            
    def generate_stream_twiml(self, call_id: int, websocket_url: str) -> str:
        """
        Generate TwiML for bidirectional media streaming.
        
        This connects the call audio to a WebSocket for real-time processing.
        """
        response = VoiceResponse()
        
        # Start with a brief pause to let things connect
        response.pause(length=1)
        
        # Say a brief introduction
        response.say(
            "Please hold while I connect you to our AI assistant.",
            voice="Polly.Joanna"
        )
        
        # Connect to media stream
        connect = Connect()
        stream = Stream(
            url=websocket_url,
            name=f"call_{call_id}"
        )
        stream.parameter(name="call_id", value=str(call_id))
        connect.append(stream)
        response.append(connect)
        
        return str(response)
        
    def generate_dtmf_twiml(self, digits: str, then_redirect: str) -> str:
        """
        Generate TwiML to send DTMF tones.
        
        Args:
            digits: The digits to send (0-9, *, #)
            then_redirect: URL to redirect to after sending tones
        """
        response = VoiceResponse()
        response.play(digits=digits)
        response.redirect(then_redirect)
        return str(response)
        
    async def send_dtmf(self, call_sid: str, digits: str):
        """
        Send DTMF tones on an active call.
        
        Args:
            call_sid: The Twilio call SID
            digits: Digits to send
        """
        try:
            # Update call with new TwiML that plays DTMF
            call = self.client.calls(call_sid).update(
                twiml=f'<Response><Play digits="{digits}"/></Response>'
            )
            return {"success": True}
        except Exception as e:
            return {"success": False, "error": str(e)}
            
    async def end_call(self, call_sid: str):
        """End an active call."""
        try:
            call = self.client.calls(call_sid).update(status="completed")
            return {"success": True}
        except Exception as e:
            return {"success": False, "error": str(e)}
            
    def get_recording(self, recording_sid: str) -> Optional[str]:
        """Get the URL for a recording."""
        try:
            recording = self.client.recordings(recording_sid).fetch()
            return f"https://api.twilio.com{recording.uri.replace('.json', '.mp3')}"
        except Exception:
            return None
            
    def get_call_status(self, call_sid: str) -> dict:
        """Get the current status of a call."""
        try:
            call = self.client.calls(call_sid).fetch()
            return {
                "status": call.status,
                "duration": call.duration,
                "direction": call.direction
            }
        except Exception as e:
            return {"error": str(e)}


class MediaStreamHandler:
    """
    Handles the WebSocket media stream from Twilio.
    
    Processes incoming audio, forwards it to the AI,
    and sends AI audio responses back to the call.
    """
    
    def __init__(
        self,
        call_id: int,
        on_audio_received: Optional[Callable] = None,
        on_call_ended: Optional[Callable] = None
    ):
        self.call_id = call_id
        self.stream_sid = None
        self.call_sid = None
        self.on_audio_received = on_audio_received
        self.on_call_ended = on_call_ended
        self.audio_buffer = bytearray()
        
    async def handle_message(self, message: str) -> Optional[str]:
        """
        Handle an incoming WebSocket message from Twilio.
        
        Args:
            message: JSON string from Twilio
            
        Returns:
            Optional response message to send back
        """
        data = json.loads(message)
        event_type = data.get("event")
        
        if event_type == "connected":
            print(f"Media stream connected for call {self.call_id}")
            return None
            
        elif event_type == "start":
            self.stream_sid = data.get("streamSid")
            self.call_sid = data.get("start", {}).get("callSid")
            print(f"Stream started: {self.stream_sid}")
            return None
            
        elif event_type == "media":
            # Incoming audio from the call
            payload = data.get("media", {}).get("payload")
            if payload and self.on_audio_received:
                # Twilio sends mulaw audio base64 encoded
                import base64
                audio_data = base64.b64decode(payload)
                await self.on_audio_received(audio_data)
            return None
            
        elif event_type == "stop":
            print(f"Stream stopped for call {self.call_id}")
            if self.on_call_ended:
                await self.on_call_ended()
            return None
            
        return None
        
    def create_audio_message(self, audio_data: bytes) -> str:
        """
        Create a media message to send audio to the call.
        
        Args:
            audio_data: Raw audio bytes (mulaw format)
            
        Returns:
            JSON string to send via WebSocket
        """
        import base64
        return json.dumps({
            "event": "media",
            "streamSid": self.stream_sid,
            "media": {
                "payload": base64.b64encode(audio_data).decode()
            }
        })
        
    def create_mark_message(self, name: str) -> str:
        """Create a mark message for synchronization."""
        return json.dumps({
            "event": "mark",
            "streamSid": self.stream_sid,
            "mark": {"name": name}
        })
        
    def create_clear_message(self) -> str:
        """Create a message to clear the audio buffer."""
        return json.dumps({
            "event": "clear",
            "streamSid": self.stream_sid
        })

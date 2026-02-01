"""
FastAPI application for the AI Phone Agent.
"""
import json
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, Request, WebSocket, HTTPException, Depends, Form
from fastapi.responses import HTMLResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, update
from pydantic import BaseModel

from app.config import get_settings
from app.models import Call, TranscriptEntry, CallStatus, get_engine, create_tables, get_session_maker
from app.call_orchestrator import CallOrchestrator

settings = get_settings()

# Global state
db_engine = None
SessionLocal = None
call_orchestrators = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler."""
    global db_engine, SessionLocal
    
    # Initialize database
    db_engine = await get_engine(settings.database_url)
    await create_tables(db_engine)
    SessionLocal = get_session_maker(db_engine)
    
    yield
    
    # Cleanup
    if db_engine:
        await db_engine.dispose()


app = FastAPI(
    title="AI Phone Agent",
    description="AI-powered phone call assistant using Twilio and OpenAI",
    lifespan=lifespan
)

# Templates
templates = Jinja2Templates(directory="templates")


async def get_db():
    """Dependency to get database session."""
    async with SessionLocal() as session:
        yield session


# Pydantic models
class CallRequest(BaseModel):
    phone_number: str
    goal: str


class CallResponse(BaseModel):
    id: int
    status: str
    call_sid: Optional[str] = None
    error: Optional[str] = None


# ============== Web Dashboard Routes ==============

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, db: AsyncSession = Depends(get_db)):
    """Main dashboard page."""
    result = await db.execute(
        select(Call).order_by(desc(Call.created_at)).limit(20)
    )
    calls = result.scalars().all()
    
    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "calls": calls,
        "CallStatus": CallStatus
    })


@app.get("/call/{call_id}", response_class=HTMLResponse)
async def call_detail(request: Request, call_id: int, db: AsyncSession = Depends(get_db)):
    """Call detail page."""
    result = await db.execute(select(Call).where(Call.id == call_id))
    call = result.scalar_one_or_none()
    
    if not call:
        raise HTTPException(status_code=404, detail="Call not found")
    
    transcript_result = await db.execute(
        select(TranscriptEntry)
        .where(TranscriptEntry.call_id == call_id)
        .order_by(TranscriptEntry.timestamp)
    )
    transcript_entries = transcript_result.scalars().all()
    
    summary = None
    if call.ai_summary:
        try:
            summary = json.loads(call.ai_summary)
        except:
            summary = {"summary": call.ai_summary}
            
    navigation_log = []
    if call.ivr_navigation_log:
        try:
            navigation_log = json.loads(call.ivr_navigation_log)
        except:
            pass
    
    return templates.TemplateResponse("call_detail.html", {
        "request": request,
        "call": call,
        "transcript_entries": transcript_entries,
        "summary": summary,
        "navigation_log": navigation_log
    })


# ============== API Routes ==============

@app.post("/api/calls", response_model=CallResponse)
async def create_call(
    call_request: CallRequest,
    db: AsyncSession = Depends(get_db)
):
    """Create and initiate a new phone call."""
    call = Call(
        phone_number=call_request.phone_number,
        goal=call_request.goal,
        status=CallStatus.PENDING.value
    )
    db.add(call)
    await db.commit()
    await db.refresh(call)
    
    orchestrator = CallOrchestrator(db, settings.base_url)
    call_orchestrators[call.id] = orchestrator
    
    result = await orchestrator.start_call(
        call_id=call.id,
        phone_number=call_request.phone_number,
        goal=call_request.goal
    )
    
    if result["success"]:
        return CallResponse(
            id=call.id,
            status="initiated",
            call_sid=result["call_sid"]
        )
    else:
        return CallResponse(
            id=call.id,
            status="failed",
            error=result.get("error")
        )


@app.get("/api/calls/{call_id}")
async def get_call(call_id: int, db: AsyncSession = Depends(get_db)):
    """Get call details."""
    result = await db.execute(select(Call).where(Call.id == call_id))
    call = result.scalar_one_or_none()
    
    if not call:
        raise HTTPException(status_code=404, detail="Call not found")
    
    return {
        "id": call.id,
        "phone_number": call.phone_number,
        "goal": call.goal,
        "status": call.status,
        "outcome": call.outcome,
        "created_at": call.created_at.isoformat() if call.created_at else None,
        "started_at": call.started_at.isoformat() if call.started_at else None,
        "ended_at": call.ended_at.isoformat() if call.ended_at else None,
        "duration_seconds": call.duration_seconds,
        "recording_url": call.recording_url,
        "ai_summary": json.loads(call.ai_summary) if call.ai_summary else None
    }


@app.get("/api/calls")
async def list_calls(
    limit: int = 20,
    offset: int = 0,
    db: AsyncSession = Depends(get_db)
):
    """List all calls."""
    result = await db.execute(
        select(Call)
        .order_by(desc(Call.created_at))
        .limit(limit)
        .offset(offset)
    )
    calls = result.scalars().all()
    
    return {
        "calls": [
            {
                "id": c.id,
                "phone_number": c.phone_number,
                "goal": c.goal[:100] + "..." if len(c.goal) > 100 else c.goal,
                "status": c.status,
                "outcome": c.outcome,
                "created_at": c.created_at.isoformat() if c.created_at else None
            }
            for c in calls
        ]
    }


# ============== Twilio Webhook Routes ==============

@app.post("/twilio/voice/{call_id}")
async def twilio_voice_webhook(call_id: int, request: Request):
    """Handle Twilio voice webhook - returns TwiML for media streaming."""
    orchestrator = call_orchestrators.get(call_id)
    if not orchestrator:
        return Response(
            content="<Response><Say>Error: Call session not found</Say></Response>",
            media_type="application/xml"
        )
    
    ws_url = f"{settings.base_url.replace('https://', 'wss://').replace('http://', 'ws://')}/media-stream/{call_id}"
    twiml = orchestrator.twilio_manager.generate_stream_twiml(call_id, ws_url)
    
    return Response(content=twiml, media_type="application/xml")


@app.post("/twilio/status/{call_id}")
async def twilio_status_callback(
    call_id: int,
    CallSid: str = Form(None),
    CallStatus: str = Form(None),
    CallDuration: str = Form(None),
    db: AsyncSession = Depends(get_db)
):
    """Handle Twilio call status updates."""
    print(f"Call {call_id} status: {CallStatus}")
    
    update_data = {}
    if CallStatus:
        status_map = {
            "completed": "completed",
            "busy": "failed",
            "failed": "failed",
            "no-answer": "failed",
            "canceled": "failed"
        }
        if CallStatus in status_map:
            update_data["status"] = status_map[CallStatus]
            
    if CallDuration:
        update_data["duration_seconds"] = float(CallDuration)
        
    if update_data:
        stmt = update(Call).where(Call.id == call_id).values(**update_data)
        await db.execute(stmt)
        await db.commit()
    
    return {"status": "ok"}


@app.post("/twilio/recording/{call_id}")
async def twilio_recording_callback(
    call_id: int,
    RecordingSid: str = Form(None),
    RecordingUrl: str = Form(None),
    db: AsyncSession = Depends(get_db)
):
    """Handle Twilio recording completion."""
    print(f"Recording for call {call_id}: {RecordingUrl}")
    
    orchestrator = call_orchestrators.get(call_id)
    if orchestrator:
        await orchestrator.handle_recording_callback(call_id, {
            "RecordingSid": RecordingSid,
            "RecordingUrl": RecordingUrl
        })
    
    return {"status": "ok"}


# ============== WebSocket Routes ==============

@app.websocket("/media-stream/{call_id}")
async def media_stream_websocket(websocket: WebSocket, call_id: int):
    """WebSocket endpoint for Twilio media streaming."""
    await websocket.accept()
    
    orchestrator = call_orchestrators.get(call_id)
    if orchestrator:
        await orchestrator.handle_media_stream(call_id, websocket)
    else:
        await websocket.close()


@app.websocket("/ws/call/{call_id}")
async def call_updates_websocket(websocket: WebSocket, call_id: int):
    """WebSocket for real-time call status updates to the dashboard."""
    await websocket.accept()
    
    try:
        while True:
            async with SessionLocal() as db:
                result = await db.execute(select(Call).where(Call.id == call_id))
                call = result.scalar_one_or_none()
                
                if call:
                    await websocket.send_json({
                        "status": call.status,
                        "outcome": call.outcome,
                        "duration": call.duration_seconds
                    })
                    
                    if call.status in ["completed", "failed"]:
                        break
                        
            await asyncio.sleep(2)
    except Exception:
        pass
    finally:
        await websocket.close()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=settings.port)

"""
Database models for storing call information and transcripts.
"""
from sqlalchemy import Column, Integer, String, Text, DateTime, Boolean, Float, Enum
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from datetime import datetime, timezone
import enum

Base = declarative_base()


class CallStatus(str, enum.Enum):
    """Status of a phone call."""
    PENDING = "pending"
    DIALING = "dialing"
    IN_PROGRESS = "in_progress"
    NAVIGATING_IVR = "navigating_ivr"
    SPEAKING_TO_HUMAN = "speaking_to_human"
    COMPLETED = "completed"
    FAILED = "failed"


class Call(Base):
    """Model representing a phone call session."""
    __tablename__ = "calls"
    
    id = Column(Integer, primary_key=True, index=True)
    call_sid = Column(String(64), unique=True, nullable=True)
    phone_number = Column(String(20), nullable=False)
    goal = Column(Text, nullable=False)
    status = Column(String(32), default=CallStatus.PENDING.value)
    
    # Timestamps
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    started_at = Column(DateTime, nullable=True)
    ended_at = Column(DateTime, nullable=True)
    duration_seconds = Column(Float, nullable=True)
    
    # Transcript and summary
    full_transcript = Column(Text, nullable=True)
    ivr_navigation_log = Column(Text, nullable=True)
    ai_summary = Column(Text, nullable=True)
    outcome = Column(String(32), nullable=True)  # success, partial, failed
    
    # Recording
    recording_url = Column(String(512), nullable=True)
    recording_sid = Column(String(64), nullable=True)
    
    # Error tracking
    error_message = Column(Text, nullable=True)


class TranscriptEntry(Base):
    """Model for individual transcript entries during a call."""
    __tablename__ = "transcript_entries"
    
    id = Column(Integer, primary_key=True, index=True)
    call_id = Column(Integer, index=True)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    speaker = Column(String(32))  # 'ai', 'ivr', 'human', 'system'
    content = Column(Text)
    action_taken = Column(String(64), nullable=True)  # e.g., 'pressed_1', 'waiting', 'speaking'


# Database setup
async def get_engine(database_url: str):
    """Create async database engine."""
    return create_async_engine(database_url, echo=False)


async def create_tables(engine):
    """Create all database tables."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


def get_session_maker(engine):
    """Get async session maker."""
    return sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

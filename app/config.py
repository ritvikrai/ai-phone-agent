"""
Configuration settings for the AI Phone Agent application.
"""
import os
from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""
    
    # Twilio Configuration
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_phone_number: str = ""
    
    # OpenAI Configuration
    openai_api_key: str = ""
    
    # Server Configuration
    base_url: str = "http://localhost:8000"
    port: int = 8000
    
    # Database
    database_url: str = "sqlite+aiosqlite:///./calls.db"
    
    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


@lru_cache()
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()

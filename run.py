#!/usr/bin/env python3
"""
Run script for the AI Phone Agent application.
"""
import uvicorn
from app.config import get_settings

if __name__ == "__main__":
    settings = get_settings()
    
    print(f"""
    ╔═══════════════════════════════════════════════════════════╗
    ║           AI Phone Agent - Starting Server                ║
    ╠═══════════════════════════════════════════════════════════╣
    ║  Dashboard: http://localhost:{settings.port}                       ║
    ║  API Docs:  http://localhost:{settings.port}/docs                  ║
    ║                                                           ║
    ║  Make sure to:                                            ║
    ║  1. Set up your .env file with credentials                ║
    ║  2. Run ngrok: ngrok http {settings.port}                         ║
    ║  3. Update BASE_URL in .env with ngrok URL                ║
    ╚═══════════════════════════════════════════════════════════╝
    """)
    
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=settings.port,
        reload=True
    )

# AI Phone Agent

An AI-powered phone call assistant that uses Twilio Voice API and OpenAI's Realtime API to automate phone calls, navigate IVR menus, and speak with humans on your behalf.

## Features

- 🤖 **AI-Powered IVR Navigation**: Automatically listens to phone menus and presses the correct keys
- 🗣️ **Real-time Conversation**: Uses OpenAI's Realtime API for natural speech
- 📞 **Twilio Integration**: Makes real phone calls via Twilio Voice API
- 📝 **Full Transcription**: Records and transcribes entire conversations
- 📊 **Dashboard**: Web-based dashboard to monitor calls and view results
- 📋 **AI Summaries**: Automatically summarizes call outcomes

## Setup

### 1. Install Dependencies

```bash
cd ai-phone-agent
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure Environment

```bash
cp .env.example .env
# Edit .env with your credentials
```

### 3. Run ngrok

```bash
ngrok http 8000
# Copy the HTTPS URL to BASE_URL in .env
```

### 4. Start the Server

```bash
python run.py
```

### 5. Open Dashboard

Navigate to `http://localhost:8000`

## Usage

1. Enter the phone number to call
2. Describe your goal (e.g., "Ask the city council how to report a missed bin collection")
3. Click "Start Call"
4. Monitor the call progress in real-time
5. View the summary and transcript when complete

## API Endpoints

- `POST /api/calls` - Start a new call
- `GET /api/calls` - List all calls
- `GET /api/calls/{id}` - Get call details

## License

MIT

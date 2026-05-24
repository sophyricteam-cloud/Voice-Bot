# Voice AI Agent — Appointment Reminder & Confirmation

An intelligent Voice AI Agent that places outbound phone calls to patients, reminding them about upcoming appointments and handling confirmations, rescheduling, or cancellations through natural conversation.

---

## How It Works

```
┌─────────────────────────────────────────────────────────┐
│                    CALL IN PROGRESS                     │
│                                                         │
│  Patient speaks  ──►  Vapi (STT)  ──►  Text             │
│                                         │               │
│                                         ▼               │
│                                 FastAPI Backend          │
│                                 (Groq LLM Brain)        │
│                                         │               │
│                                         ▼               │
│  Patient hears   ◄──  Vapi (TTS)  ◄──  Text             │
│                                                         │
└─────────────────────────────────────────────────────────┘
```

1. **Frontend Dashboard** — A web interface to enter patient details and trigger outbound calls.
2. **FastAPI Backend** — Acts as the "brain" of the agent. Receives speech-to-text from Vapi, generates intelligent responses via Groq, and streams them back.
3. **Vapi** — Handles telephony (outbound calling), speech-to-text transcription, and text-to-speech synthesis.
4. **Groq API** — Powers the conversational AI with ultra-low latency LLM inference.

---

## Features

- **Appointment Confirmation** — Greets the patient, states appointment details, and confirms.
- **Rescheduling Flow** — Detects reschedule requests and proposes alternative time slots.
- **Cancellation Flow** — Handles cancellation requests with reason collection.
- **Clinic Info** — Provides directions, parking, and location details.
- **Preparation Reminders** — Reminds patients to bring ID, insurance cards, etc.
- **Wrong Number Handling** — Gracefully apologizes and ends the call.
- **Voicemail Detection** — Leaves a clear voicemail if no one picks up.
- **Live Dashboard** — Real-time call status, duration, transcript, and summary updates.

---

## Project Structure

```
voice-agent/
├── backend/
│   ├── config.py           # Configuration (pydantic-settings)
│   ├── main.py             # FastAPI app — endpoints, LLM proxy, webhooks
│   ├── prompts.py          # System prompt builder for the voice agent
│   ├── requirements.txt    # Python dependencies
│   └── test_app.py         # Unit tests
├── frontend/
│   ├── index.html          # Dashboard UI
│   ├── style.css           # Styling (dark glassmorphism theme)
│   └── script.js           # Call trigger & status polling
├── .env.example            # Environment variable template
├── .gitignore
└── README.md
```

---

## Setup

### Prerequisites

- Python 3.10+
- [Vapi](https://vapi.ai) account (free tier available)
- [Groq](https://console.groq.com) API key (free tier available)
- [ngrok](https://ngrok.com) for tunneling webhooks

### 1. Install Dependencies

```bash
python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # macOS/Linux

pip install -r backend/requirements.txt
```

### 2. Configure Environment

Copy the example and fill in your credentials:

```bash
cp .env.example .env
```

Required variables (see `.env.example`):
- `GROQ_API_KEY` — Your Groq API key
- `VAPI_API_KEY` — Your Vapi API key
- `VAPI_PHONE_NUMBER_ID` — Phone number ID from Vapi dashboard
- `VAPI_ASSISTANT_ID` — Assistant ID from Vapi dashboard

### 3. Configure Vapi Assistant

1. Create an Assistant in the Vapi dashboard.
2. Set the model to **Custom LLM**.
3. Point the **Server URL** to your ngrok URL + `/chat/completions`.
4. Choose your preferred STT (e.g., Deepgram) and TTS (e.g., ElevenLabs) providers.

### 4. Run

Terminal 1 — Start the backend:
```bash
cd backend
python main.py
```

Terminal 2 — Expose via ngrok:
```bash
ngrok http 8000
```

### 5. Use

1. Open `http://localhost:8000` in your browser.
2. Fill in patient name, phone number, doctor, appointment details.
3. Click **Place Call**.
4. The dashboard shows live call status, and once complete, displays duration, summary, and full transcript.

---

## API Endpoints

| Endpoint | Method | Description |
|---|---|---|
| `/health` | GET | Health check |
| `/chat/completions` | POST | Custom LLM endpoint (Vapi → Groq proxy) |
| `/api/trigger-call` | POST | Trigger an outbound call |
| `/api/vapi-webhook` | POST | Receive call status updates from Vapi |
| `/api/call-status/{id}` | GET | Poll call status |
| `/api/calls` | GET | List all calls |

---

## Tech Stack

- **Backend**: FastAPI, Uvicorn, OpenAI SDK (for Groq), httpx
- **Frontend**: Vanilla HTML/CSS/JS with glassmorphism design
- **AI**: Groq API (LLM), Vapi (telephony + STT + TTS)

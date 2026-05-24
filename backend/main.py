import json
import uuid
import logging
from datetime import datetime
from typing import Optional

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from openai import AsyncOpenAI
from pydantic import BaseModel

from config import get_settings
from prompts import build_system_prompt

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("voice-agent")

# ---------------------------------------------------------------------------
# Settings & Clients
# ---------------------------------------------------------------------------
settings = get_settings()

groq_client = AsyncOpenAI(
    api_key=settings.GROQ_API_KEY,
    base_url=settings.GROQ_BASE_URL,
)

# ---------------------------------------------------------------------------
# In-Memory Stores
# ---------------------------------------------------------------------------
# Maps call_id -> appointment context (used to inject system prompt)
appointment_store: dict[str, dict] = {}

# Maps call_id -> call status info (for frontend polling)
call_status_store: dict[str, dict] = {}


# ---------------------------------------------------------------------------
# Helper: Dynamic Ngrok Detection
# ---------------------------------------------------------------------------
def get_ngrok_url() -> Optional[str]:
    """
    Attempts to fetch the active public tunnel URL from the local ngrok API.
    Enables automatic zero-configuration for Custom LLM callbacks.
    """
    try:
        import httpx
        # Query ngrok local client API
        resp = httpx.get("http://localhost:4040/api/tunnels", timeout=1.5)
        if resp.status_code == 200:
            tunnels = resp.json().get("tunnels", [])
            for t in tunnels:
                if t.get("proto") in ("http", "https"):
                    url = t.get("public_url")
                    if url:
                        # Normalize to https
                        if url.startswith("http://"):
                            url = url.replace("http://", "https://")
                        return url
    except Exception as e:
        logger.debug(f"Could not dynamically detect ngrok tunnel: {e}")
    return None


# ---------------------------------------------------------------------------
# FastAPI App
# ---------------------------------------------------------------------------
app = FastAPI(
    title="Voice AI Agent",
    description="Appointment Reminder & Confirmation Voice Agent",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Health Check
# ---------------------------------------------------------------------------
@app.get("/health")
async def health_check():
    """Simple health check to verify server is reachable."""
    return {"status": "ok", "model": settings.GROQ_MODEL}



# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------
class TriggerCallRequest(BaseModel):
    """Request body for triggering an outbound call."""
    patient_name: str
    phone_number: str  # E.164 format, e.g. +11234567890
    doctor_name: str
    appointment_date: str  # e.g. "Monday, June 2nd, 2025"
    appointment_time: str  # e.g. "2:30 PM"
    appointment_type: str  # e.g. "General Checkup"
    clinic_name: Optional[str] = "Sunrise Health Clinic"


# ---------------------------------------------------------------------------
# POST /chat/completions — Custom LLM endpoint for Vapi
# ---------------------------------------------------------------------------
@app.post("/chat/completions")
async def chat_completions(request: Request):
    """
    Receives an OpenAI-compatible chat completion request from Vapi.
    Injects the appointment-specific system prompt, forwards to Groq,
    and streams the response back as SSE.
    """
    body = await request.json()

    # --- Detailed logging of incoming Vapi request ---
    logger.info(f"[/chat/completions] Full request keys: {list(body.keys())}")
    logger.info(f"[/chat/completions] call field: {body.get('call', 'NOT PRESENT')}")

    messages = body.get("messages", [])
    tools = body.get("tools", None)
    temperature = body.get("temperature", 0.7)

    logger.info(f"[/chat/completions] Received {len(messages)} messages, tools={'yes' if tools else 'no'}")
    for i, msg in enumerate(messages):
        role = msg.get('role', '?')
        content = str(msg.get('content', ''))[:80]
        logger.info(f"  msg[{i}] role={role} content={content}...")

    # --- Inject / replace system prompt with our appointment-specific one ---
    # Vapi sends a call object in the metadata or we can extract the
    # phone number from the messages to look up appointment context.
    # We look for the call metadata that Vapi sends.
    call_info = body.get("call", {})
    call_id = call_info.get("id", "")
    customer_number = call_info.get("customer", {}).get("number", "")

    # Look up appointment context by call_id
    appointment = appointment_store.get(call_id, None)

    if appointment:
        system_prompt = build_system_prompt(
            patient_name=appointment["patient_name"],
            doctor_name=appointment["doctor_name"],
            appointment_date=appointment["appointment_date"],
            appointment_time=appointment["appointment_time"],
            appointment_type=appointment["appointment_type"],
            clinic_name=appointment.get("clinic_name", "Sunrise Health Clinic"),
        )
        # Replace or prepend the system message
        if messages and messages[0].get("role") == "system":
            messages[0]["content"] = system_prompt
        else:
            messages.insert(0, {"role": "system", "content": system_prompt})
    else:
        # Fallback: no appointment context found for this call_id.
        # Try to find by customer phone number first.
        matched = False
        if customer_number:
            for cid, appt in appointment_store.items():
                if appt.get("phone_number") == customer_number:
                    appointment = appt
                    system_prompt = build_system_prompt(
                        patient_name=appointment["patient_name"],
                        doctor_name=appointment["doctor_name"],
                        appointment_date=appointment["appointment_date"],
                        appointment_time=appointment["appointment_time"],
                        appointment_type=appointment["appointment_type"],
                        clinic_name=appointment.get("clinic_name", "Sunrise Health Clinic"),
                    )
                    if messages and messages[0].get("role") == "system":
                        messages[0]["content"] = system_prompt
                    else:
                        messages.insert(0, {"role": "system", "content": system_prompt})
                    matched = True
                    break

        # If no matched context exists (e.g. clicking 'Talk' on the Vapi dashboard directly),
        # inject a default mock context so the agent behaves as expected.
        if not matched:
            logger.warning(
                f"No appointment context found for call_id={call_id}. "
                f"Using default fallback appointment context."
            )
            system_prompt = build_system_prompt(
                patient_name="John Doe",
                doctor_name="Smith",
                appointment_date="tomorrow",
                appointment_time="2:00 PM",
                appointment_type="Routine Dental Cleaning",
                clinic_name="Sunrise Health Clinic"
            )
            if messages and messages[0].get("role") == "system":
                messages[0]["content"] = system_prompt
            else:
                messages.insert(0, {"role": "system", "content": system_prompt})

    # --- Forward to Groq (OpenAI-compatible) ---
    kwargs = {
        "model": settings.GROQ_MODEL,
        "messages": messages,
        "temperature": temperature,
        "stream": True,
    }

    if tools:
        kwargs["tools"] = tools

    async def stream_response():
        """Generator that yields SSE chunks from Groq."""
        try:
            stream = await groq_client.chat.completions.create(**kwargs)

            async for chunk in stream:
                chunk_dict = chunk.model_dump()
                yield f"data: {json.dumps(chunk_dict)}\n\n"

            yield "data: [DONE]\n\n"

        except Exception as e:
            logger.error(f"Groq streaming error: {type(e).__name__}: {e}", exc_info=True)
            error_chunk = {
                "choices": [
                    {
                        "delta": {
                            "content": "I'm sorry, I'm experiencing a technical issue. Please call our clinic directly for assistance."
                        },
                        "index": 0,
                        "finish_reason": "stop",
                    }
                ]
            }
            yield f"data: {json.dumps(error_chunk)}\n\n"
            yield "data: [DONE]\n\n"

    return StreamingResponse(
        stream_response(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# POST /api/trigger-call — Triggers an outbound call via Vapi
# ---------------------------------------------------------------------------
@app.post("/api/trigger-call")
async def trigger_call(req: TriggerCallRequest):
    """
    Triggers an outbound call via Vapi's API.
    Stores the appointment context in memory so that when Vapi
    calls /chat/completions, we can inject the correct system prompt.
    """
    logger.info(
        f"[/api/trigger-call] Triggering call to {req.phone_number} "
        f"for patient {req.patient_name}"
    )

    # Build the system prompt for this call
    system_prompt = build_system_prompt(
        patient_name=req.patient_name,
        doctor_name=req.doctor_name,
        appointment_date=req.appointment_date,
        appointment_time=req.appointment_time,
        appointment_type=req.appointment_type,
        clinic_name=req.clinic_name,
    )

    # Vapi outbound call payload
    vapi_payload = {
        "assistantId": settings.VAPI_ASSISTANT_ID,
        "phoneNumberId": settings.VAPI_PHONE_NUMBER_ID,
        "customer": {
            "number": req.phone_number,
            "name": req.patient_name,
        },
        "assistantOverrides": {
            "variableValues": {
                "patientName": req.patient_name,
                "doctorName": req.doctor_name,
                "appointmentDate": req.appointment_date,
                "appointmentTime": req.appointment_time,
                "appointmentType": req.appointment_type,
            },
        },
    }

    # Dynamically inject the active ngrok URL as the custom LLM server URL and Webhook server URL
    ngrok_url = get_ngrok_url()
    if ngrok_url:
        logger.info(f"Dynamically overriding Custom LLM URL to: {ngrok_url}/chat/completions")
        # Injects the live LLM endpoint
        vapi_payload["assistantOverrides"]["model"] = {
            "provider": "custom-llm",
            "url": f"{ngrok_url}/chat/completions",
            "model": settings.GROQ_MODEL,
        }
        # Injects the live webhook endpoint for status & transcript updates on the frontend dashboard
        vapi_payload["assistantOverrides"]["serverUrl"] = f"{ngrok_url}/api/vapi-webhook"
        logger.info(f"Dynamically overriding Webhook URL to: {ngrok_url}/api/vapi-webhook")
    else:
        logger.warning("Could not dynamically detect ngrok URL. Falling back to dashboard-configured URL.")


    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://api.vapi.ai/call",
                json=vapi_payload,
                headers={
                    "Authorization": f"Bearer {settings.VAPI_API_KEY}",
                    "Content-Type": "application/json",
                },
                timeout=30.0,
            )

        if response.status_code in (200, 201):
            call_data = response.json()
            call_id = call_data.get("id", str(uuid.uuid4()))

            # Store appointment context keyed by call_id
            appointment_store[call_id] = {
                "patient_name": req.patient_name,
                "phone_number": req.phone_number,
                "doctor_name": req.doctor_name,
                "appointment_date": req.appointment_date,
                "appointment_time": req.appointment_time,
                "appointment_type": req.appointment_type,
                "clinic_name": req.clinic_name,
            }

            # Initialize call status
            call_status_store[call_id] = {
                "call_id": call_id,
                "status": "queued",
                "patient_name": req.patient_name,
                "phone_number": req.phone_number,
                "started_at": datetime.now().isoformat(),
                "ended_at": None,
                "duration": None,
                "summary": None,
            }

            logger.info(f"Call triggered successfully. Call ID: {call_id}")

            return JSONResponse(
                status_code=200,
                content={
                    "success": True,
                    "call_id": call_id,
                    "message": f"Call to {req.patient_name} initiated successfully.",
                },
            )
        else:
            logger.error(
                f"Vapi API error: {response.status_code} — {response.text}"
            )
            return JSONResponse(
                status_code=response.status_code,
                content={
                    "success": False,
                    "message": f"Vapi API error: {response.text}",
                },
            )

    except Exception as e:
        logger.error(f"Error triggering call: {e}")
        return JSONResponse(
            status_code=500,
            content={"success": False, "message": str(e)},
        )


# ---------------------------------------------------------------------------
# POST /api/vapi-webhook — Receives call status updates from Vapi
# ---------------------------------------------------------------------------
@app.post("/api/vapi-webhook")
async def vapi_webhook(request: Request):
    """
    Webhook endpoint for Vapi to send call status updates.
    Updates the in-memory call status store.
    """
    body = await request.json()
    message_type = body.get("message", {}).get("type", "")
    call_info = body.get("message", {}).get("call", {})
    call_id = call_info.get("id", "")

    logger.info(f"[Webhook] type={message_type}, call_id={call_id}")

    if call_id and call_id in call_status_store:
        if message_type == "status-update":
            status = body.get("message", {}).get("status", "")
            call_status_store[call_id]["status"] = status

        elif message_type == "end-of-call-report":
            call_status_store[call_id]["status"] = "ended"
            call_status_store[call_id]["ended_at"] = datetime.now().isoformat()
            call_status_store[call_id]["duration"] = body.get("message", {}).get(
                "durationSeconds", None
            )
            call_status_store[call_id]["summary"] = body.get("message", {}).get(
                "summary", None
            )
            # Also store the full transcript if available
            call_status_store[call_id]["transcript"] = body.get("message", {}).get(
                "transcript", None
            )

    return JSONResponse(status_code=200, content={"ok": True})


# ---------------------------------------------------------------------------
# GET /api/call-status/{call_id} — Frontend polls this for live updates
# ---------------------------------------------------------------------------
@app.get("/api/call-status/{call_id}")
async def get_call_status(call_id: str):
    """Returns the current status of a call."""
    status = call_status_store.get(call_id)
    if status:
        return JSONResponse(status_code=200, content=status)
    return JSONResponse(
        status_code=404,
        content={"error": "Call not found"},
    )


# ---------------------------------------------------------------------------
# GET /api/calls — Returns all calls (for the dashboard)
# ---------------------------------------------------------------------------
@app.get("/api/calls")
async def get_all_calls():
    """Returns all call statuses, most recent first."""
    calls = sorted(
        call_status_store.values(),
        key=lambda c: c.get("started_at", ""),
        reverse=True,
    )
    return JSONResponse(status_code=200, content=calls)


# ---------------------------------------------------------------------------
# Resolve static directory relative to main.py's location
import os
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.join(os.path.dirname(BASE_DIR), "frontend")

app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")


# ---------------------------------------------------------------------------
# Entry Point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn

    logger.info(f"Starting Voice AI Agent on {settings.HOST}:{settings.PORT}")
    uvicorn.run(
        "main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=True,
    )

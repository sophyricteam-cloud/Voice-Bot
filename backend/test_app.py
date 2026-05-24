"""
Mock test script to verify FastAPI endpoints and custom LLM stream proxying.
Uses unittest.mock to mock Groq API calls so it runs without network or API keys.
"""

import sys
import os
import asyncio
from unittest.mock import AsyncMock, MagicMock

# Add current directory to path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from fastapi.testclient import TestClient
import main


# Setup unittest mocks for the OpenAI client
class AsyncIterator:
    """Mock async iterator for Streaming response."""
    def __init__(self, items):
        self.items = items
        self.idx = 0

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.idx < len(self.items):
            item = self.items[self.idx]
            self.idx += 1
            return item
        else:
            raise StopAsyncIteration


def test_chat_completions():
    print("Running chat completions endpoint test...")
    client = TestClient(main.app)

    # 1. Setup mock appointment context in main's store
    mock_call_id = "test-call-123"
    main.appointment_store[mock_call_id] = {
        "patient_name": "Alice Johnson",
        "phone_number": "+15551234567",
        "doctor_name": "Evans",
        "appointment_date": "Tuesday, June 3rd",
        "appointment_time": "10:00 AM",
        "appointment_type": "Dental Cleaning",
        "clinic_name": "Sunrise Health Clinic"
    }

    # 2. Mock the AsyncOpenAI chat completions create method
    mock_chunk_1 = MagicMock()
    mock_chunk_1.model_dump.return_value = {
        "choices": [{"delta": {"content": "Hello Alice, this "}, "index": 0}]
    }
    
    mock_chunk_2 = MagicMock()
    mock_chunk_2.model_dump.return_value = {
        "choices": [{"delta": {"content": "is Sarah from Sunrise."}, "index": 0}]
    }

    mock_stream = AsyncIterator([mock_chunk_1, mock_chunk_2])
    
    # Inject mock
    main.groq_client.chat.completions.create = AsyncMock(return_value=mock_stream)

    # 3. Call the chat completion endpoint
    payload = {
        "model": "openai/gpt-oss-120b",
        "messages": [
            {"role": "user", "content": "Hello"}
        ],
        "temperature": 0.7,
        "call": {
            "id": mock_call_id,
            "customer": {"number": "+15551234567"}
        }
    }

    response = client.post("/chat/completions", json=payload)
    
    # 4. Verify status and streamed content
    print(f"Response status: {response.status_code}")
    assert response.status_code == 200
    
    body_text = response.text
    print("Streamed output:")
    print(body_text)
    
    # Verify that correct system prompt was injected by checking if the doctor name is Alice's doctor (Evans)
    call_args = main.groq_client.chat.completions.create.call_args[1]
    system_prompt = call_args["messages"][0]["content"]
    print("Injected System Prompt Snippet:")
    print(system_prompt[:200] + "...")
    
    assert "Alice Johnson" in system_prompt
    assert "Dr. Evans" in system_prompt
    assert "Dental Cleaning" in system_prompt
    
    assert "Hello Alice, this" in body_text
    assert "is Sarah from Sunrise." in body_text
    print("Chat completions test passed successfully!")


def test_trigger_call_and_webhooks():
    print("\nRunning trigger call and webhook tests...")
    client = TestClient(main.app)

    # Mock the Vapi /call HTTP POST response
    mock_vapi_response = MagicMock()
    mock_vapi_response.status_code = 201
    mock_vapi_response.json.return_value = {"id": "mock-call-id-abc"}

    # Mock the httpx AsyncClient post call
    original_post = main.httpx.AsyncClient.post
    
    # Helper to mock async post
    async def mock_post(*args, **kwargs):
        return mock_vapi_response
        
    main.httpx.AsyncClient.post = mock_post

    # 1. Trigger call
    trigger_payload = {
        "patient_name": "Bob Smith",
        "phone_number": "+15559876543",
        "doctor_name": "Davis",
        "appointment_date": "Wednesday, June 4th",
        "appointment_time": "11:30 AM",
        "appointment_type": "Eye Exam"
    }
    
    response = client.post("/api/trigger-call", json=trigger_payload)
    print(f"Trigger call status: {response.status_code}")
    print(response.json())
    assert response.status_code == 200
    assert response.json()["success"] is True
    assert response.json()["call_id"] == "mock-call-id-abc"

    # 2. Check call status store is initialized
    status_response = client.get("/api/call-status/mock-call-id-abc")
    print(f"Status check response: {status_response.json()}")
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "queued"

    # 3. Simulate status-update webhook
    webhook_payload = {
        "message": {
            "type": "status-update",
            "status": "ringing",
            "call": {
                "id": "mock-call-id-abc"
            }
        }
    }
    webhook_response = client.post("/api/vapi-webhook", json=webhook_payload)
    assert webhook_response.status_code == 200
    
    status_response2 = client.get("/api/call-status/mock-call-id-abc")
    print(f"Status after ringing webhook: {status_response2.json()}")
    assert status_response2.json()["status"] == "ringing"

    # Restore post method
    main.httpx.AsyncClient.post = original_post
    print("Trigger call and webhook tests passed successfully!")


if __name__ == "__main__":
    test_chat_completions()
    test_trigger_call_and_webhooks()

import pytest
import asyncio
from unittest.mock import AsyncMock
from fastapi import WebSocket
from fastapi.testclient import TestClient
import uuid
from datetime import datetime

from main import app
from lake.models import Email
from api.websocket import ConnectionManager, manager

def test_websocket_inbox_ping_pong():
    client = TestClient(app)
    with client.websocket_connect("/ws/inbox") as websocket:
        websocket.send_text("ping")
        data = websocket.receive_text()
        assert data == "pong"

def test_websocket_jobs_ping_pong():
    client = TestClient(app)
    with client.websocket_connect("/ws/jobs/job-123") as websocket:
        websocket.send_text("ping")
        data = websocket.receive_text()
        assert data == "pong"

@pytest.mark.asyncio
async def test_connection_manager_broadcast():
    custom_manager = ConnectionManager()
    mock_ws = AsyncMock(spec=WebSocket)
    
    await custom_manager.connect(mock_ws, "test_topic")
    assert mock_ws in custom_manager.active_connections["test_topic"]
    
    test_msg = {"event": "notification", "data": "new_update"}
    await custom_manager.broadcast(test_msg, "test_topic")
    mock_ws.send_json.assert_called_once_with(test_msg)
    
    custom_manager.disconnect(mock_ws, "test_topic")
    assert "test_topic" not in custom_manager.active_connections

@pytest.mark.asyncio
async def test_websocket_chat_stream(db_session):
    # Seed an email in the test database using current db_session
    email_id = uuid.uuid4()
    email = Email(
        id=email_id,
        thread_id="t-ws-chat-1",
        subject="Logistics Mobile App Proposal",
        sender="sales-logistics@example.com",
        recipients=[],
        sent_at=datetime.utcnow(),
        cleaned_body="We need a custom mobile app for our drivers and dispatchers.",
        is_business_opportunity=True,
        category="Project Proposal / Lead",
        urgency=4,
        confidence=0.9
    )
    db_session.add(email)
    await db_session.commit()  # Flush and commit to transactional savepoint
    
    def run_ws_client():
        # Use TestClient to connect to websocket
        client = TestClient(app)
        with client.websocket_connect("/ws/chat") as websocket:
            websocket.send_json({"message": "dispatchers mobile app"})
            
            tokens = []
            done_received = False
            citations = []
            
            # Read messages until we hit done or timeout
            for _ in range(30):
                try:
                    resp = websocket.receive_json()
                    if resp.get("event") == "token":
                        tokens.append(resp.get("text"))
                    elif resp.get("event") == "done":
                        done_received = True
                        citations = resp.get("citations", [])
                        break
                except Exception:
                    break
            return tokens, done_received, citations

    tokens, done_received, citations = await asyncio.to_thread(run_ws_client)
                
    assert len(tokens) > 0
    assert done_received is True
    assert len(citations) > 0
    assert "mobile app" in citations[0]["subject"].lower()
    assert len(citations[0]["sender"]) > 0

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
async def test_websocket_chat_stream(db_session, monkeypatch):
    # This test covers the streaming protocol + citations; run it in local mode
    # so the online-mode anonymisation scope (covered by its own test below)
    # doesn't alter retrieval inputs.
    monkeypatch.setenv("LLM_MODE", "local")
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


@pytest.mark.asyncio
async def test_chat_rag_context_is_anonymised_online(monkeypatch):
    """Gap-2/3 regression: in online mode the LLM prompt must contain only
    placeholder tokens, while the user-facing answer is re-hydrated.

    Retrieval is faked (its ranking is covered by test_retrieval.py) so this
    test is hermetic against whatever else is in the dev database."""
    import api.websocket as ws_mod

    monkeypatch.setenv("LLM_MODE", "online")

    source = {
        "id": str(uuid.uuid4()),
        "subject": "Delivery App Quotation",
        "sender": "John Doe <john.doe@example.com>",
        "sent_at": None,
        "cleaned_body": "John Doe wants a delivery app built. Contact john.doe@example.com.",
        "category": "Project Proposal / Lead",
        "vector_score": 1.0,
        "fts_score": 1.0,
    }

    async def fake_retrieve(query_text, session, limit=3, embedding_text=None):
        return [source]

    monkeypatch.setattr(ws_mod, "hybrid_retrieve_emails", fake_retrieve)

    captured = {}

    def fake_chat_stream(prompt):
        captured["prompt"] = prompt
        # Reference every person token the scope assigned (the NER can
        # false-positive on the question, so numbers aren't predictable).
        # Split the first one across chunks to exercise the holdback
        # rehydrator.
        import re as _re
        tokens_in_prompt = list(dict.fromkeys(_re.findall(r"\[PERSON_\d+\]", prompt))) or ["[PERSON_1]"]
        first, rest = tokens_in_prompt[0], tokens_in_prompt[1:]

        async def gen():
            yield f"Quote requested by {first[:5]}"
            yield f"{first[5:]}"
            for tok in rest:
                yield f" and {tok}"
            yield ", see [1]."
        return gen()

    monkeypatch.setattr(ws_mod.llm_provider, "chat_stream", fake_chat_stream)

    def run_ws_client():
        client = TestClient(app)
        with client.websocket_connect("/ws/chat") as websocket:
            websocket.send_json({"message": "delivery app quotation"})
            tokens, full_text = [], None
            for _ in range(30):
                resp = websocket.receive_json()
                if resp.get("event") == "token":
                    tokens.append(resp.get("text"))
                elif resp.get("event") == "done":
                    full_text = resp.get("full_text")
                    break
            return tokens, full_text

    tokens, full_text = await asyncio.to_thread(run_ws_client)

    # The prompt sent to the (cloud) LLM never contained raw PII
    prompt = captured["prompt"]
    assert "John Doe" not in prompt
    assert "john.doe@example.com" not in prompt
    assert "[PERSON_" in prompt
    assert "[EMAIL_" in prompt

    # But the user sees the real name, both streamed and in the final text
    streamed = "".join(tokens)
    assert "John Doe" in streamed
    assert "[PERSON_" not in streamed
    assert full_text is not None and "John Doe" in full_text
    # Citation markers pass through untouched
    assert "[1]" in streamed


@pytest.mark.asyncio
async def test_chat_analytics_branch_is_anonymised_online(monkeypatch):
    """Analytics branch: the question goes anonymised to intent/SQL/vis LLM
    calls, generated SQL is re-hydrated before local execution, sample rows are
    scrubbed before the visualization prompt, and the chart config shown to the
    user is re-hydrated. Email-address assertions are used because Presidio's
    EMAIL recognizer is deterministic (regex-based)."""
    import api.websocket as ws_mod

    monkeypatch.setenv("LLM_MODE", "online")

    captured = {}

    async def fake_intent(q):
        captured["intent_q"] = q
        return "ANALYTICS"

    async def fake_gen_sql(q):
        captured["sql_q"] = q
        # Echo the (anonymised) question into the SQL so the handler's
        # de-anonymisation round-trip is observable at execution time.
        return f"SELECT count(*) AS count FROM pool.emails -- {q}"

    async def fake_execute(sql, session):
        captured["executed_sql"] = sql
        return [{"sender": "John Doe <john.doe@example.com>", "count": 3}]

    async def fake_vis(q, columns, rows):
        captured["vis_q"] = q
        captured["vis_rows"] = rows
        # Echo a token back in the title to verify config re-hydration
        import re as _re
        tok = (_re.findall(r"\[EMAIL_\d+\]", str(rows)) or ["[EMAIL_1]"])[0]
        return {"type": "table", "config": {"title": f"Emails from {tok}", "columns": ["sender", "count"]}}

    monkeypatch.setattr(ws_mod, "route_user_intent", fake_intent)
    monkeypatch.setattr(ws_mod, "generate_sql_query", fake_gen_sql)
    monkeypatch.setattr(ws_mod, "is_sql_safe", lambda sql: True)
    monkeypatch.setattr(ws_mod, "execute_readonly_query", fake_execute)
    monkeypatch.setattr(ws_mod, "determine_visualization", fake_vis)

    question = "How many emails did john.doe@example.com send?"

    def run_ws_client():
        client = TestClient(app)
        with client.websocket_connect("/ws/chat") as websocket:
            websocket.send_json({"message": question})
            analytics = None
            for _ in range(60):
                resp = websocket.receive_json()
                if resp.get("event") == "analytics":
                    analytics = resp
                elif resp.get("event") == "done":
                    break
            return analytics

    analytics = await asyncio.to_thread(run_ws_client)

    # Every LLM-bound text was anonymised (EMAIL detection is deterministic)
    for key in ("intent_q", "sql_q", "vis_q"):
        assert "john.doe@example.com" not in captured[key], key
    assert "[EMAIL_" in captured["sql_q"]

    # The SQL executed against local Postgres was re-hydrated
    assert "john.doe@example.com" in captured["executed_sql"]
    assert "[EMAIL_" not in captured["executed_sql"]

    # The sample rows passed to the visualization LLM were scrubbed
    assert "john.doe@example.com" not in str(captured["vis_rows"][:3])

    # The user-facing payload: config title re-hydrated, data rows raw
    assert analytics is not None
    assert "john.doe@example.com" in analytics["config"]["title"]
    assert analytics["data"][0]["sender"] == "John Doe <john.doe@example.com>"

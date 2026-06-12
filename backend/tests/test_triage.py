import uuid
import pytest
from datetime import datetime
from sqlalchemy import select

from lake.models import RawEmail, Email, Rubric
from pipeline.triage import run_triage_pipeline
import pipeline.triage as triage


async def _seed_raw_email(db_session, body: str) -> RawEmail:
    """A raw-lake email that passes the Stage A automated-sender filter."""
    # Ensure an active rubric exists (pipeline refuses to run without one)
    res = await db_session.execute(select(Rubric).where(Rubric.is_active == True))
    if res.scalars().first() is None:
        db_session.add(Rubric(
            name=f"Triage Test Rubric {uuid.uuid4()}",
            categories=[{"name": "Project Proposal / Lead", "description": "Project inquiries"}],
            opportunity_definition="Any request for a software project quote.",
            is_active=True,
        ))
        await db_session.flush()

    raw = RawEmail(
        id=uuid.uuid4(),
        source_id="triage-test",
        message_id=f"<triage-embed-{uuid.uuid4()}>",
        received_at=datetime.utcnow(),
        payload={
            "subject": "Projektanfrage Web Shop",
            "sender": "lead@firma-example.de",
            "recipients": [],
            "sent_at": datetime.utcnow().isoformat(),
            "body": body,
            "thread_id": "t-triage-embed",
            "message_id": "<triage-embed>",
        },
        status="unprocessed",
    )
    db_session.add(raw)
    await db_session.flush()
    return raw


@pytest.mark.asyncio
async def test_embedding_input_is_anonymised_in_online_mode(db_session, monkeypatch):
    """Gap-1 regression: the embedding API must never see raw PII."""
    monkeypatch.setenv("LLM_MODE", "online")

    captured = {}

    async def fake_embed(text):
        captured["text"] = text
        return [0.0] * 384

    monkeypatch.setattr(triage.llm_provider, "get_embedding", fake_embed)

    raw = await _seed_raw_email(
        db_session,
        "My name is John Doe. We want a price quote for a delivery app. "
        "Reach me at john.doe@example.com."
    )

    assert await run_triage_pipeline(raw.id, db_session) is True

    assert "John Doe" not in captured["text"]
    assert "john.doe@example.com" not in captured["text"]
    assert "[PERSON_" in captured["text"]
    assert "[EMAIL_" in captured["text"]

    # The pool row still shows the user the real, re-hydrated data
    res = await db_session.execute(select(Email).where(Email.raw_email_id == raw.id))
    pool_email = res.scalars().first()
    assert pool_email is not None
    assert pool_email.embedding is not None


@pytest.mark.asyncio
async def test_embedding_input_is_raw_in_local_mode(db_session, monkeypatch):
    """Local mode: nothing leaves the machine, so the raw body is embedded."""
    monkeypatch.setenv("LLM_MODE", "local")

    captured = {}

    async def fake_embed(text):
        captured["text"] = text
        return [0.0] * 384

    monkeypatch.setattr(triage.llm_provider, "get_embedding", fake_embed)

    raw = await _seed_raw_email(
        db_session,
        "My name is John Doe. We want a price quote for a delivery app."
    )

    assert await run_triage_pipeline(raw.id, db_session) is True
    assert "John Doe" in captured["text"]

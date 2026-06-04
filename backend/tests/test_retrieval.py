import pytest
import uuid
from datetime import datetime
from lake.models import Email
from pipeline.retrieval import hybrid_retrieve_emails

@pytest.mark.asyncio
async def test_hybrid_retrieve_empty_query(db_session):
    results = await hybrid_retrieve_emails("", db_session)
    assert results == []
    
    results_whitespace = await hybrid_retrieve_emails("   ", db_session)
    assert results_whitespace == []

@pytest.mark.asyncio
async def test_hybrid_retrieve_results(db_session):
    # Insert mock emails
    email1 = Email(
        id=uuid.uuid4(),
        thread_id="thread-1",
        subject="Request for Delivery App proposal",
        sender="Alice Mueller <alice@example.com>",
        recipients=[],
        sent_at=datetime.utcnow(),
        cleaned_body="We need a custom iOS and Android delivery app developed for our logistics team. Please send pricing.",
        is_business_opportunity=True,
        category="Project Proposal / Lead",
        embedding=[0.1] * 384,
        reviewed=False
    )
    email2 = Email(
        id=uuid.uuid4(),
        thread_id="thread-2",
        subject="Meeting request",
        sender="Bob Connor <bob@example.com>",
        recipients=[],
        sent_at=datetime.utcnow(),
        cleaned_body="Let's schedule a call to discuss our Shopify webstore proposal.",
        is_business_opportunity=True,
        category="Project Proposal / Lead",
        embedding=[0.2] * 384,
        reviewed=False
    )
    email3 = Email(
        id=uuid.uuid4(),
        thread_id="thread-3",
        subject="Out of Office",
        sender="Charlie <charlie@example.com>",
        recipients=[],
        sent_at=datetime.utcnow(),
        cleaned_body="I am out of the office today.",
        is_business_opportunity=False, # Should not be returned (only business opportunities are searched)
        category="Administrative / Internal",
        embedding=[0.1] * 384,
        reviewed=False
    )
    
    db_session.add_all([email1, email2, email3])
    await db_session.flush()
    
    # Run hybrid retrieval
    results = await hybrid_retrieve_emails("delivery app proposal", db_session, limit=5)
    
    # Assertions
    assert len(results) >= 1
    returned_ids = {r["id"] for r in results}
    
    # Charlie's email should not be returned (is_business_opportunity is False)
    assert str(email3.id) not in returned_ids
    
    # The first email contains keywords matching terms "delivery app proposal", so it should rank higher
    first_result = results[0]
    assert first_result["id"] == str(email1.id)
    assert first_result["subject"] == "Request for Delivery App proposal"
    assert first_result["sender"] == "Alice Mueller <alice@example.com>"
    assert first_result["category"] == "Project Proposal / Lead"
    assert "vector_score" in first_result
    assert "fts_score" in first_result

import pytest
import uuid
from datetime import datetime
from lake.models import Email, PIIMapping, Rubric
from gateway.pii import PIIGateway

@pytest.mark.asyncio
async def test_get_emails_empty(async_client):
    response = await async_client.get("/api/v1/emails/")
    assert response.status_code == 200
    assert response.json() == []

@pytest.mark.asyncio
async def test_get_emails_and_details_with_pii(async_client, db_session):
    # Setup parent email and PII mappings
    email_id = uuid.uuid4()
    gateway = PIIGateway()
    
    # 1. Insert parent email
    email = Email(
        id=email_id,
        thread_id="thread-t1",
        subject="eCommerce Project Inquiry",
        sender="Jane Miller <jane.miller@example.com>",
        recipients=[],
        sent_at=datetime.utcnow(),
        cleaned_body="We need a new shopify webstore. Contact me at [EMAIL_1].",
        category="Project Proposal / Lead",
        is_business_opportunity=True,
        urgency=4,
        confidence=0.9,
        # Structured values containing PII tokens
        summary="Requesting shopify proposal from [PERSON_1].",
        sender_intent="Client wants a proposal.",
        suggested_action="Email [PERSON_1] at [EMAIL_1]."
    )
    db_session.add(email)
    await db_session.flush()
    
    # 2. Insert PII mappings
    m1 = PIIMapping(
        email_id=email_id,
        token="[PERSON_1]",
        encrypted_value=gateway.encrypt("Jane Miller"),
        entity_type="PERSON"
    )
    m2 = PIIMapping(
        email_id=email_id,
        token="[EMAIL_1]",
        encrypted_value=gateway.encrypt("jane.miller@example.com"),
        entity_type="EMAIL"
    )
    db_session.add_all([m1, m2])
    await db_session.flush()
    
    # 3. Test Email list endpoint
    list_resp = await async_client.get("/api/v1/emails/")
    assert list_resp.status_code == 200
    results = list_resp.json()
    assert len(results) == 1
    assert results[0]["id"] == str(email_id)
    assert results[0]["subject"] == "eCommerce Project Inquiry"
    
    # 4. Test Email detail endpoint (should automatically re-hydrate PII)
    detail_resp = await async_client.get(f"/api/v1/emails/{email_id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    
    # Verify PII re-hydration occurred in backend response
    assert "[PERSON_1]" not in detail["summary"]
    assert "Jane Miller" in detail["summary"]
    assert "[EMAIL_1]" not in detail["suggested_action"]
    assert "jane.miller@example.com" in detail["suggested_action"]
    assert detail["reviewed"] is False

@pytest.mark.asyncio
async def test_patch_email_reviewed_status(async_client, db_session):
    email_id = uuid.uuid4()
    email = Email(
        id=email_id,
        thread_id="t2",
        subject="Billing Query",
        sender="billing@example.com",
        recipients=[],
        sent_at=datetime.utcnow(),
        cleaned_body="Body",
        is_business_opportunity=True,
        reviewed=False
    )
    db_session.add(email)
    await db_session.flush()
    
    # Patch reviewed status to True
    patch_resp = await async_client.patch(
        f"/api/v1/emails/{email_id}",
        json={"reviewed": True}
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["reviewed"] is True
    
    # Double check database state
    db_val = await db_session.get(Email, email_id)
    assert db_val.reviewed is True

@pytest.mark.asyncio
async def test_get_metrics_endpoints(async_client, db_session):
    # Insert one opportunity to generate non-zero metrics
    email = Email(
        id=uuid.uuid4(),
        thread_id="t3",
        subject="Project",
        sender="client@example.com",
        recipients=[],
        sent_at=datetime.utcnow(),
        cleaned_body="Body",
        is_business_opportunity=True,
        category="Project Proposal / Lead",
        urgency=3
    )
    db_session.add(email)
    await db_session.flush()
    
    # Test summary stats
    resp_sum = await async_client.get("/api/v1/metrics/summary")
    assert resp_sum.status_code == 200
    assert resp_sum.json()["total_opportunities"] == 1
    
    # Test category distribution
    resp_cat = await async_client.get("/api/v1/metrics/categories")
    assert resp_cat.status_code == 200
    assert len(resp_cat.json()) >= 1
    
    # Test opportunity trend aggregation
    resp_trend = await async_client.get("/api/v1/metrics/opportunities-trend?period=day")
    assert resp_trend.status_code == 200
    assert len(resp_trend.json()) >= 1

@pytest.mark.asyncio
async def test_rubrics_creation_and_activation(async_client, db_session):
    # List rubrics
    list_resp = await async_client.get("/api/v1/rubrics/")
    assert list_resp.status_code == 200
    # One default rubric is seeded in conftest.py, so it should be in the list
    assert len(list_resp.json()) >= 1
    
    # Create new rubric
    new_rubric_payload = {
        "name": "Custom Mobile App Rubric",
        "opportunity_definition": "Test definition",
        "categories": [
            {"name": "App Proposal", "description": "Mobile app requests"}
        ]
    }
    
    create_resp = await async_client.post("/api/v1/rubrics/", json=new_rubric_payload)
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["name"] == "Custom Mobile App Rubric"
    assert created["is_active"] is False # newly created rubric is NOT activated automatically

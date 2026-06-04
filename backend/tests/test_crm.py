import pytest
import uuid
import os
from datetime import datetime
from sqlalchemy import select

from lake.models import RawCRMDeal, CRMDeal, CRMPIIMapping
from gateway.pii import PIIGateway
from providers.llm import get_llm_provider, get_llm_mode
from pipeline.crm_triage import run_crm_triage_pipeline

@pytest.mark.asyncio
async def test_crm_ingest_and_triage(async_client, db_session):
    # Trigger ingestion
    ingest_resp = await async_client.post("/api/v1/crm/ingest")
    assert ingest_resp.status_code == 201
    assert ingest_resp.json()["processed_new_deals"] >= 3

    # Check pool database count
    stmt = select(CRMDeal)
    res = await db_session.execute(stmt)
    deals = res.scalars().all()
    assert len(deals) >= 3

    # Check that at least one is a business opportunity
    opportunity_deals = [d for d in deals if d.is_business_opportunity]
    assert len(opportunity_deals) >= 1

@pytest.mark.asyncio
async def test_list_crm_deals(async_client, db_session):
    # Ingest mock deals first
    await async_client.post("/api/v1/crm/ingest")

    # Get all deals
    resp = await async_client.get("/api/v1/crm/deals/")
    assert resp.status_code == 200
    assert len(resp.json()) >= 3

    # Filter opportunities only
    resp_opp = await async_client.get("/api/v1/crm/deals/?is_opportunity=true")
    assert resp_opp.status_code == 200
    for deal in resp_opp.json():
        assert deal["is_business_opportunity"] is True

@pytest.mark.asyncio
async def test_crm_deal_detail_and_pii_hydration(async_client, db_session):
    # Ingest mock deals
    await async_client.post("/api/v1/crm/ingest")

    # Find the Sporty GmbH deal (should contain PII like Peter Schmidt)
    stmt = select(CRMDeal).where(CRMDeal.company == "Sporty GmbH")
    res = await db_session.execute(stmt)
    deal = res.scalars().first()
    assert deal is not None

    # Retrieve via API detail endpoint
    detail_resp = await async_client.get(f"/api/v1/crm/deals/{deal.id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()

    # Verify PII was re-hydrated correctly
    assert "Peter Schmidt" in detail["notes"]
    assert "p.schmidt@sportygmbh.de" in detail["notes"]
    assert detail["reviewed"] is False

@pytest.mark.asyncio
async def test_patch_crm_deal_reviewed(async_client, db_session):
    # Seed a deal
    deal = CRMDeal(
        id=uuid.uuid4(),
        title="Mock Deal",
        company="M Müller",
        notes="Notes content",
        is_business_opportunity=True,
        reviewed=False
    )
    db_session.add(deal)
    await db_session.flush()

    # Toggle reviewed to true
    patch_resp = await async_client.patch(
        f"/api/v1/crm/deals/{deal.id}",
        json={"reviewed": True}
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["reviewed"] is True

    # Double check DB status
    db_deal = await db_session.get(CRMDeal, deal.id)
    assert db_deal.reviewed is True

@pytest.mark.asyncio
async def test_crm_metrics_summary(async_client, db_session):
    # Ingest mock deals
    await async_client.post("/api/v1/crm/ingest")

    # Fetch crm metrics summary
    metrics_resp = await async_client.get("/api/v1/crm/metrics/summary")
    assert metrics_resp.status_code == 200
    metrics = metrics_resp.json()
    assert metrics["total_deals"] >= 3
    assert metrics["total_value"] > 0.0
    assert metrics["total_opportunities"] >= 1
    assert metrics["opportunity_value"] > 0.0

@pytest.mark.asyncio
async def test_local_sovereignty_pii_bypass(db_session, monkeypatch):
    # Set LLM_MODE to local
    monkeypatch.setenv("LLM_MODE", "local")
    
    # Verify helper resolves local mode
    assert get_llm_mode() == "local"

    # Insert raw deal with PII in notes
    raw = RawCRMDeal(
        id=uuid.uuid4(),
        source_id="manual",
        deal_id="deal-sovereign-001",
        received_at=datetime.utcnow(),
        payload={
            "title": "Local Sovereignty Test",
            "company": "Local Corp",
            "contact_name": "John Doe",
            "deal_value": 10000.0,
            "deal_stage": "Lead",
            "notes": "John Doe requested a call at john.doe@localcorp.com."
        },
        status="unprocessed"
    )
    db_session.add(raw)
    await db_session.commit()

    # Run pipeline in local mode
    success = await run_crm_triage_pipeline(raw.id, db_session)
    assert success is True

    # Fetch pool deal
    stmt = select(CRMDeal).where(CRMDeal.raw_crm_deal_id == raw.id)
    res = await db_session.execute(stmt)
    pool_deal = res.scalars().first()
    assert pool_deal is not None

    # Assert notes and evaluations were written directly WITHOUT anonymization
    assert "John Doe" in pool_deal.notes
    assert "john.doe@localcorp.com" in pool_deal.notes

    # Assert no PII mappings were generated
    pii_stmt = select(CRMPIIMapping).where(CRMPIIMapping.crm_deal_id == pool_deal.id)
    pii_res = await db_session.execute(pii_stmt)
    mappings = pii_res.scalars().all()
    assert len(mappings) == 0

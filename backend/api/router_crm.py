from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, update
from typing import List, Optional
from uuid import UUID, uuid4
from datetime import datetime
from pydantic import BaseModel

from lake.database import get_db
from lake.models import RawCRMDeal, CRMDeal, CRMPIIMapping
from gateway.pii import PIIGateway
from pipeline.crm_triage import run_crm_triage_pipeline

router = APIRouter(prefix="/crm", tags=["CRM"])

pii_gateway = PIIGateway()

# Pydantic Schemas
class CRMDealSummaryResponse(BaseModel):
    id: UUID
    title: str
    company: str
    contact_name: Optional[str] = None
    deal_value: Optional[float] = None
    deal_stage: Optional[str] = None
    category: Optional[str] = None
    is_business_opportunity: bool
    urgency: Optional[int] = None
    summary: Optional[str] = None
    reviewed: bool
    created_at: datetime

    class Config:
        from_attributes = True

class CRMDealDetailResponse(BaseModel):
    id: UUID
    title: str
    company: str
    contact_name: Optional[str] = None
    deal_value: Optional[float] = None
    deal_stage: Optional[str] = None
    notes: str
    category: Optional[str] = None
    sender_intent: Optional[str] = None
    is_business_opportunity: bool
    urgency: Optional[int] = None
    summary: Optional[str] = None
    suggested_action: Optional[str] = None
    confidence: Optional[float] = None
    reviewed: bool
    created_at: datetime

    class Config:
        from_attributes = True

class CRMUpdatePayload(BaseModel):
    reviewed: Optional[bool] = None

class CRMMetricsSummary(BaseModel):
    total_deals: int
    total_value: float
    total_opportunities: int
    opportunity_value: float
    average_urgency: float

# Routes
@router.get("/deals/", response_model=List[CRMDealSummaryResponse])
async def list_crm_deals(
    is_opportunity: Optional[bool] = Query(None),
    reviewed: Optional[bool] = Query(None),
    stage: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db)
):
    """
    List processed CRM deals from the pool, with optional filters.
    """
    stmt = select(CRMDeal)
    
    if is_opportunity is not None:
        stmt = stmt.where(CRMDeal.is_business_opportunity == is_opportunity)
    if reviewed is not None:
        stmt = stmt.where(CRMDeal.reviewed == reviewed)
    if stage is not None:
        stmt = stmt.where(CRMDeal.deal_stage == stage)
        
    stmt = stmt.order_by(CRMDeal.created_at.desc()).limit(limit).offset(offset)
    res = await db.execute(stmt)
    deals = res.scalars().all()
    return deals

@router.get("/deals/{deal_id}", response_model=CRMDealDetailResponse)
async def get_crm_deal_detail(deal_id: UUID, db: AsyncSession = Depends(get_db)):
    """
    Retrieve full details of a specific CRM deal, automatically re-hydrating PII notes and summary.
    """
    stmt = select(CRMDeal).where(CRMDeal.id == deal_id)
    res = await db.execute(stmt)
    deal = res.scalars().first()
    
    if not deal:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"CRM Deal with ID {deal_id} not found."
        )

    # Re-hydrate PII tokens
    de_notes = await pii_gateway.deanonymize(deal.notes, deal.id, db, mapping_model=CRMPIIMapping)
    de_summary = await pii_gateway.deanonymize(deal.summary, deal.id, db, mapping_model=CRMPIIMapping)
    de_action = await pii_gateway.deanonymize(deal.suggested_action, deal.id, db, mapping_model=CRMPIIMapping)
    de_intent = await pii_gateway.deanonymize(deal.sender_intent, deal.id, db, mapping_model=CRMPIIMapping)

    # Return detail response with re-hydrated fields
    return CRMDealDetailResponse(
        id=deal.id,
        title=deal.title,
        company=deal.company,
        contact_name=deal.contact_name,
        deal_value=deal.deal_value,
        deal_stage=deal.deal_stage,
        notes=de_notes,
        category=deal.category,
        sender_intent=de_intent,
        is_business_opportunity=deal.is_business_opportunity,
        urgency=deal.urgency,
        summary=de_summary,
        suggested_action=de_action,
        confidence=deal.confidence,
        reviewed=deal.reviewed,
        created_at=deal.created_at
    )

@router.patch("/deals/{deal_id}", response_model=CRMDealSummaryResponse)
async def patch_crm_deal(deal_id: UUID, payload: CRMUpdatePayload, db: AsyncSession = Depends(get_db)):
    """
    Update reviewed flag of a CRM deal.
    """
    stmt = select(CRMDeal).where(CRMDeal.id == deal_id)
    res = await db.execute(stmt)
    deal = res.scalars().first()
    
    if not deal:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"CRM Deal with ID {deal_id} not found."
        )

    update_data = payload.dict(exclude_unset=True)
    for key, val in update_data.items():
        setattr(deal, key, val)
        
    await db.commit()
    await db.refresh(deal)
    return deal

@router.get("/metrics/summary", response_model=CRMMetricsSummary)
async def get_crm_metrics_summary(db: AsyncSession = Depends(get_db)):
    """
    Get aggregated analytical summaries of pool CRM deals.
    """
    # 1. Total deals & value
    stmt_totals = select(
        func.count(CRMDeal.id),
        func.coalesce(func.sum(CRMDeal.deal_value), 0.0)
    )
    res_totals = await db.execute(stmt_totals)
    total_deals, total_value = res_totals.fetchone() or (0, 0.0)

    # 2. Opportunity specific
    stmt_opps = select(
        func.count(CRMDeal.id),
        func.coalesce(func.sum(CRMDeal.deal_value), 0.0),
        func.coalesce(func.avg(CRMDeal.urgency), 1.0)
    ).where(CRMDeal.is_business_opportunity == True)
    res_opps = await db.execute(stmt_opps)
    opps_count, opps_value, avg_urgency = res_opps.fetchone() or (0, 0.0, 1.0)

    return CRMMetricsSummary(
        total_deals=total_deals,
        total_value=total_value,
        total_opportunities=opps_count,
        opportunity_value=opps_value,
        average_urgency=float(avg_urgency)
    )

@router.post("/ingest", status_code=status.HTTP_201_CREATED)
async def trigger_crm_ingest(db: AsyncSession = Depends(get_db)):
    """
    Trigger mock CRM deal ingestion and process through pipeline immediately.
    """
    mock_deals = [
        {
            "deal_id": "hubspot-deal-001",
            "title": "Shopify Rebuild & ERP Sync",
            "company": "Sporty GmbH",
            "contact_name": "Peter Schmidt",
            "deal_value": 45000.0,
            "deal_stage": "Proposal",
            "notes": "Meeting with Peter Schmidt. They need to migrate their legacy Magento store to Shopify Plus and sync all inventory logs with SAP. Budget is 45k. High priority, they want to start next month. You can reach Peter at p.schmidt@sportygmbh.de or +49 89 543210."
        },
        {
            "deal_id": "hubspot-deal-002",
            "title": "Wordpress Security Audit",
            "company": "Müller Tech",
            "contact_name": "Sarah Müller",
            "deal_value": 5000.0,
            "deal_stage": "Lead",
            "notes": "Sarah Müller asked if we can perform a basic security audit on their team's intranet Wordpress site. No rush, standard compliance requirement. Email: s.mueller@muellertech.de."
        },
        {
            "deal_id": "hubspot-deal-003",
            "title": "Software License Sale Proposal",
            "company": "HR Solutions",
            "contact_name": "John Recruiter",
            "deal_value": 12000.0,
            "deal_stage": "Lead",
            "notes": "Cold outreach from John Recruiter from HR Solutions. He is trying to pitch their automated employee onboarding software licenses to our HR team. Wants to schedule a sales call."
        }
    ]

    ingested_count = 0
    for deal in mock_deals:
        # Check if already exists in lake
        exist_stmt = select(RawCRMDeal).where(RawCRMDeal.deal_id == deal["deal_id"])
        exist_res = await db.execute(exist_stmt)
        if exist_res.scalars().first():
            continue

        raw = RawCRMDeal(
            id=uuid4(),
            source_id="hubspot_sync",
            deal_id=deal["deal_id"],
            received_at=datetime.utcnow(),
            payload=deal,
            status="unprocessed"
        )
        db.add(raw)
        await db.commit()

        # Run triage pipeline synchronously for immediate feedback
        success = await run_crm_triage_pipeline(raw.id, db)
        if success:
            ingested_count += 1

    return {"message": "CRM Deal ingestion run completed", "processed_new_deals": ingested_count}

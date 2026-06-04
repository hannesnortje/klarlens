from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from typing import List, Optional
from uuid import UUID

from lake.database import get_db
from lake.models import Email
from api.schemas import EmailSummaryResponse, EmailDetailResponse, EmailUpdate
from pipeline.triage import pii_gateway

router = APIRouter(prefix="/emails", tags=["Emails"])

@router.get("/", response_model=List[EmailSummaryResponse])
async def list_emails(
    is_opportunity: Optional[bool] = Query(None, alias="is_opportunity"),
    reviewed: Optional[bool] = Query(None),
    category: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db)
):
    """
    List processed emails in the pool, filterable by business opportunity flag, 
    review status, or category. Results are ordered by sent_at descending.
    """
    stmt = select(Email)
    
    # Apply filters
    if is_opportunity is not None:
        stmt = stmt.where(Email.is_business_opportunity == is_opportunity)
    if reviewed is not None:
        stmt = stmt.where(Email.reviewed == reviewed)
    if category is not None:
        stmt = stmt.where(Email.category == category)
        
    stmt = stmt.order_by(desc(Email.sent_at)).limit(limit).offset(offset)
    
    res = await db.execute(stmt)
    emails = res.scalars().all()
    return emails


@router.get("/{email_id}", response_model=EmailDetailResponse)
async def get_email_detail(email_id: UUID, db: AsyncSession = Depends(get_db)):
    """
    Fetch a detailed email view, re-hydrating/decrypting all PII placeholders in 
    the summary, suggested action, and sender intent using the local key store.
    """
    stmt = select(Email).where(Email.id == email_id)
    res = await db.execute(stmt)
    email_rec = res.scalars().first()
    
    if not email_rec:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Email with ID {email_id} not found"
        )
        
    # Re-hydrate/deanonymize LLM fields on-the-fly for presentation in the UI
    de_sender_intent = await pii_gateway.deanonymize(email_rec.sender_intent, email_rec.id, db)
    de_summary = await pii_gateway.deanonymize(email_rec.summary, email_rec.id, db)
    de_suggested_action = await pii_gateway.deanonymize(email_rec.suggested_action, email_rec.id, db)
    
    # Return detail response schema
    return EmailDetailResponse(
        id=email_rec.id,
        raw_email_id=email_rec.raw_email_id,
        thread_id=email_rec.thread_id,
        subject=email_rec.subject,
        sender=email_rec.sender,
        recipients=email_rec.recipients,
        sent_at=email_rec.sent_at,
        cleaned_body=email_rec.cleaned_body,
        category=email_rec.category,
        sender_intent=de_sender_intent,
        is_business_opportunity=email_rec.is_business_opportunity,
        urgency=email_rec.urgency,
        summary=de_summary,
        suggested_action=de_suggested_action,
        confidence=email_rec.confidence,
        reviewed=email_rec.reviewed,
        created_at=email_rec.created_at
    )


@router.patch("/{email_id}", response_model=EmailSummaryResponse)
async def update_email(
    email_id: UUID, 
    payload: EmailUpdate, 
    db: AsyncSession = Depends(get_db)
):
    """
    Update classification metadata, reviewed flag, or override pipeline assignments.
    """
    stmt = select(Email).where(Email.id == email_id)
    res = await db.execute(stmt)
    email_rec = res.scalars().first()
    
    if not email_rec:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Email with ID {email_id} not found"
        )
        
    # Apply modifications
    update_data = payload.dict(exclude_unset=True)
    for field, value in update_data.items():
        setattr(email_rec, field, value)
        
    await db.commit()
    await db.refresh(email_rec)
    return email_rec

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from typing import List
from uuid import UUID

from lake.database import get_db
from lake.models import Rubric
from api.schemas import RubricCreate, RubricResponse

router = APIRouter(prefix="/rubrics", tags=["Rubrics"])

@router.get("/", response_model=List[RubricResponse])
async def list_rubrics(db: AsyncSession = Depends(get_db)):
    """
    List all user-defined classification rubrics.
    """
    stmt = select(Rubric).order_by(Rubric.created_at.desc())
    res = await db.execute(stmt)
    rubrics = res.scalars().all()
    return rubrics


@router.post("/", response_model=RubricResponse, status_code=status.HTTP_201_CREATED)
async def create_rubric(payload: RubricCreate, db: AsyncSession = Depends(get_db)):
    """
    Create a new email triage rubric (definition rules + named categories).
    Does not activate it automatically.
    """
    # Check if a rubric with same name already exists
    stmt = select(Rubric).where(Rubric.name == payload.name)
    res = await db.execute(stmt)
    if res.scalars().first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"A rubric named '{payload.name}' already exists."
        )

    # Convert Pydantic categories to dicts for JSONB
    categories_json = [cat.dict() for cat in payload.categories]

    rubric = Rubric(
        name=payload.name,
        categories=categories_json,
        opportunity_definition=payload.opportunity_definition,
        is_active=False
    )
    
    db.add(rubric)
    await db.commit()
    await db.refresh(rubric)
    return rubric


@router.put("/{rubric_id}/activate", response_model=RubricResponse)
async def activate_rubric(rubric_id: UUID, db: AsyncSession = Depends(get_db)):
    """
    Set a rubric as active and mark all other rubrics as inactive.
    """
    # 1. Verify existence of the rubric
    stmt = select(Rubric).where(Rubric.id == rubric_id)
    res = await db.execute(stmt)
    rubric = res.scalars().first()
    
    if not rubric:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Rubric with ID {rubric_id} not found."
        )

    # 2. Deactivate all rubrics
    await db.execute(
        update(Rubric).values(is_active=False)
    )

    # 3. Activate target rubric
    rubric.is_active = True
    await db.commit()
    await db.refresh(rubric)
    return rubric

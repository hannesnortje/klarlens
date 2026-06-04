from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Dict, Any

from lake.database import get_db
from metrics.manager import MetricsManager

router = APIRouter(prefix="/metrics", tags=["Metrics"])

@router.get("/summary")
async def get_summary(db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """
    Get high-level summary counters: total emails, opportunities count, average urgency.
    """
    return await MetricsManager.get_summary_stats(db)


@router.get("/categories")
async def get_categories(db: AsyncSession = Depends(get_db)) -> List[Dict[str, Any]]:
    """
    Get counts of emails classified into different category names.
    """
    return await MetricsManager.get_category_distribution(db)


@router.get("/opportunities-trend")
async def get_trend(
    period: str = Query("day", regex="^(day|week|month)$"),
    db: AsyncSession = Depends(get_db)
) -> List[Dict[str, Any]]:
    """
    Get opportunities counts aggregated over time. 
    Options for query 'period' are: 'day', 'week', or 'month'.
    """
    return await MetricsManager.get_opportunity_trend(db, period)

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, desc, and_, cast, Integer
from typing import Dict, List, Any
from datetime import datetime

from lake.models import Email

class MetricsManager:
    """
    Semantic metrics layer performing analytical database queries over pool.emails.
    """
    @staticmethod
    async def get_summary_stats(session: AsyncSession) -> Dict[str, Any]:
        """
        Fetch overall counts and average metrics.
        """
        # Query 1: Total processed emails
        total_stmt = select(func.count(Email.id))
        total_res = await session.execute(total_stmt)
        total_emails = total_res.scalar() or 0

        # Query 2: Opportunity counts (total, reviewed, unreviewed)
        opp_stmt = select(
            func.count(Email.id).label("total"),
            func.sum(cast(Email.reviewed, Integer)).label("reviewed")
        ).where(Email.is_business_opportunity == True)
        
        opp_res = await session.execute(opp_stmt)
        opp_row = opp_res.first()
        
        total_opps = 0
        reviewed_opps = 0
        if opp_row:
            total_opps = opp_row.total or 0
            reviewed_opps = opp_row.reviewed or 0
        unreviewed_opps = total_opps - reviewed_opps

        # Query 3: Average urgency for opportunities
        avg_urgency_stmt = select(func.avg(Email.urgency)).where(
            and_(Email.is_business_opportunity == True, Email.urgency != None)
        )
        avg_urgency_res = await session.execute(avg_urgency_stmt)
        avg_urgency = avg_urgency_res.scalar() or 0.0

        return {
            "total_emails": total_emails,
            "total_opportunities": total_opps,
            "unreviewed_opportunities": unreviewed_opps,
            "reviewed_opportunities": reviewed_opps,
            "average_urgency": round(float(avg_urgency), 2)
        }

    @staticmethod
    async def get_category_distribution(session: AsyncSession) -> List[Dict[str, Any]]:
        """
        Fetch count of emails grouped by category, ordered by volume descending.
        """
        stmt = select(
            Email.category,
            func.count(Email.id).label("count")
        ).group_by(Email.category).order_by(desc("count"))
        
        res = await session.execute(stmt)
        rows = res.all()
        
        return [
            {"category": row.category or "Unclassified", "count": row.count}
            for row in rows
        ]

    @staticmethod
    async def get_opportunity_trend(session: AsyncSession, period: str = "day") -> List[Dict[str, Any]]:
        """
        Fetch opportunity counts aggregated over time (daily, weekly, monthly).
        """
        allowed_periods = ["day", "week", "month"]
        if period not in allowed_periods:
            period = "day"

        # SQLite/Postgres date truncation aggregation
        # Inside Docker, we run Postgres. We use date_trunc.
        # Fallback to simple date conversion if connection is not postgres (e.g. tests running sqlite)
        # We can dynamically inspect connection dialect.
        dialect_name = session.bind.dialect.name
        
        if dialect_name == "postgresql":
            trunc_field = func.date_trunc(period, Email.sent_at)
        else:
            # Fallback for SQLite testing (using strftime)
            if period == "day":
                trunc_field = func.strftime("%Y-%m-%d", Email.sent_at)
            elif period == "week":
                # Aggregate by year and week
                trunc_field = func.strftime("%Y-W%W", Email.sent_at)
            else:
                trunc_field = func.strftime("%Y-%m", Email.sent_at)

        stmt = select(
            trunc_field.label("time_bucket"),
            func.count(Email.id).label("count")
        ).where(
            Email.is_business_opportunity == True
        ).group_by(
            "time_bucket"
        ).order_by(
            "time_bucket"
        )

        res = await session.execute(stmt)
        rows = res.all()

        trend = []
        for row in rows:
            bucket = row.time_bucket
            # Format datetime object back to string for frontend consumption
            if isinstance(bucket, datetime):
                if period == "day":
                    bucket_str = bucket.strftime("%Y-%m-%d")
                elif period == "week":
                    bucket_str = bucket.strftime("%Y-W%U")
                else:
                    bucket_str = bucket.strftime("%Y-%m")
            else:
                bucket_str = str(bucket)
                
            trend.append({
                "time_bucket": bucket_str,
                "count": row.count
            })
            
        return trend

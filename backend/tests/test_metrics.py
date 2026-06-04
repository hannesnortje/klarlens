import pytest
import uuid
from datetime import datetime, timedelta
from lake.models import Email
from metrics.manager import MetricsManager

@pytest.mark.asyncio
async def test_metrics_empty(db_session):
    stats = await MetricsManager.get_summary_stats(db_session)
    assert stats["total_emails"] == 0
    assert stats["total_opportunities"] == 0
    assert stats["unreviewed_opportunities"] == 0
    assert stats["reviewed_opportunities"] == 0
    assert stats["average_urgency"] == 0.0
    
    categories = await MetricsManager.get_category_distribution(db_session)
    assert categories == []

@pytest.mark.asyncio
async def test_metrics_calculations(db_session):
    # Insert structured emails
    now = datetime.utcnow()
    
    e1 = Email(
        id=uuid.uuid4(),
        thread_id="t1",
        subject="Project 1",
        sender="client1@example.com",
        recipients=[],
        sent_at=now,
        cleaned_body="Body",
        is_business_opportunity=True,
        category="Project Proposal / Lead",
        urgency=5,
        reviewed=False
    )
    e2 = Email(
        id=uuid.uuid4(),
        thread_id="t2",
        subject="Project 2",
        sender="client2@example.com",
        recipients=[],
        sent_at=now - timedelta(days=1),
        cleaned_body="Body",
        is_business_opportunity=True,
        category="Project Proposal / Lead",
        urgency=3,
        reviewed=True
    )
    e3 = Email(
        id=uuid.uuid4(),
        thread_id="t3",
        subject="Spam email",
        sender="spammer@example.com",
        recipients=[],
        sent_at=now,
        cleaned_body="Body",
        is_business_opportunity=False,
        category="Spam / Recruiter",
        urgency=None,
        reviewed=False
    )
    
    db_session.add_all([e1, e2, e3])
    await db_session.flush()
    
    # 1. Test summary statistics
    stats = await MetricsManager.get_summary_stats(db_session)
    assert stats["total_emails"] == 3
    assert stats["total_opportunities"] == 2
    assert stats["reviewed_opportunities"] == 1
    assert stats["unreviewed_opportunities"] == 1
    assert stats["average_urgency"] == 4.0 # (5 + 3) / 2
    
    # 2. Test category distribution
    categories = await MetricsManager.get_category_distribution(db_session)
    # Ordered by count descending
    assert len(categories) == 2
    assert categories[0]["category"] == "Project Proposal / Lead"
    assert categories[0]["count"] == 2
    assert categories[1]["category"] == "Spam / Recruiter"
    assert categories[1]["count"] == 1
    
    # 3. Test trends (daily aggregation)
    trend = await MetricsManager.get_opportunity_trend(db_session, period="day")
    assert len(trend) >= 1
    # Check that counts are aggregations of opportunities
    total_trend_count = sum(t["count"] for t in trend)
    assert total_trend_count == 2

import pytest
import uuid
from datetime import datetime, timedelta
from lake.models import Email, CRMDeal
from pipeline.analytics import (
    route_user_intent,
    generate_sql_query,
    is_sql_safe,
    execute_readonly_query,
    determine_visualization,
    get_tables_recursive
)
import sqlparse

@pytest.mark.asyncio
async def test_intent_routing():
    # Test text queries and their classifications
    assert await route_user_intent("how many emails do we have?") == "ANALYTICS"
    assert await route_user_intent("show the average deal value") == "ANALYTICS"
    assert await route_user_intent("give me a count of crm deals in the proposal stage") == "ANALYTICS"
    assert await route_user_intent("find the email sent by Alice") == "RETRIEVAL"
    assert await route_user_intent("summarize what Bob said about the proposal") == "RETRIEVAL"
    assert await route_user_intent("") == "RETRIEVAL"

@pytest.mark.asyncio
async def test_sql_generation():
    # Test SQL generation from natural queries
    query = "emails received over time"
    sql = await generate_sql_query(query)
    assert "SELECT" in sql.upper()
    assert "emails" in sql.lower()

def test_sql_safety_validation():
    # Test safe queries
    assert is_sql_safe("SELECT * FROM pool.emails") is True
    assert is_sql_safe("SELECT count(*) FROM pool.crm_deals GROUP BY deal_stage") is True
    assert is_sql_safe("SELECT e.subject, d.title FROM pool.emails e JOIN pool.crm_deals d ON e.id = d.id") is True
    assert is_sql_safe("SELECT * FROM (SELECT id FROM pool.emails) sub") is True
    
    # Test empty or whitespace queries
    assert is_sql_safe("") is False
    assert is_sql_safe("   ") is False
    
    # Test multiple statements
    assert is_sql_safe("SELECT * FROM pool.emails; SELECT * FROM pool.crm_deals") is False
    
    # Test non-SELECT queries
    assert is_sql_safe("INSERT INTO pool.emails (subject) VALUES ('test')") is False
    assert is_sql_safe("UPDATE pool.emails SET category = 'Spam'") is False
    assert is_sql_safe("DELETE FROM pool.crm_deals WHERE id = 1") is False
    assert is_sql_safe("DROP TABLE pool.emails") is False
    assert is_sql_safe("ALTER TABLE pool.emails ADD COLUMN test INTEGER") is False
    
    # Test forbidden keywords inside keywords context
    assert is_sql_safe("SELECT * FROM pool.emails; DROP TABLE pool.emails;") is False
    
    # Test unauthorized tables
    assert is_sql_safe("SELECT * FROM auth.users") is False
    assert is_sql_safe("SELECT * FROM pool.rubrics") is False
    assert is_sql_safe("SELECT * FROM public.some_other_table") is False
    assert is_sql_safe("SELECT * FROM pool.emails JOIN public.secrets ON 1=1") is False

@pytest.mark.asyncio
async def test_readonly_execution(db_session):
    # Insert some dummy test data
    now = datetime.utcnow().replace(tzinfo=None)
    
    e1 = Email(
        id=uuid.uuid4(),
        thread_id="t1",
        subject="Project Quote Request",
        sender="bob@example.com",
        recipients=[],
        sent_at=now,
        cleaned_body="Please send a quote.",
        is_business_opportunity=True,
        category="Project Proposal / Lead",
        urgency=5,
        reviewed=False
    )
    
    db_session.add(e1)
    await db_session.flush()
    
    # 1. Execute safe SELECT query
    sql = "SELECT subject, category, urgency FROM pool.emails WHERE is_business_opportunity = TRUE;"
    rows = await execute_readonly_query(sql, db_session)
    assert len(rows) == 1
    assert rows[0]["subject"] == "Project Quote Request"
    assert rows[0]["urgency"] == 5
    
    # 2. Execute unsafe query expecting ValueError
    unsafe_sql = "DELETE FROM pool.emails;"
    with pytest.raises(ValueError, match="Security violation"):
        await execute_readonly_query(unsafe_sql, db_session)

@pytest.mark.asyncio
async def test_visualization_mapping():
    # 1. Test metric value classification (single row, single column)
    rows_metric = [{"total_deals": 15}]
    vis_metric = await determine_visualization("total crm deals count", ["total_deals"], rows_metric)
    # Check that LLM or rule-based fallback classified it correctly
    assert vis_metric["type"] in ["metric_value", "chart_bar", "table"]
    
    # 2. Test chart line classification (date present)
    rows_line = [
        {"day": "2026-06-01", "count": 5},
        {"day": "2026-06-02", "count": 8}
    ]
    vis_line = await determine_visualization("emails received per day", ["day", "count"], rows_line)
    # Should classify to chart_line
    assert vis_line["type"] in ["chart_line", "table"]
    
    # 3. Test chart bar classification
    rows_bar = [
        {"category": "Lead", "count": 10},
        {"category": "Proposal", "count": 4}
    ]
    vis_bar = await determine_visualization("crm deals by stage", ["category", "count"], rows_bar)
    assert vis_bar["type"] in ["chart_bar", "table"]

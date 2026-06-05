import asyncio
import pytest
import pytest_asyncio
from unittest.mock import AsyncMock
from httpx import AsyncClient, ASGITransport
from sqlalchemy import text, select
from sqlalchemy.ext.asyncio import async_sessionmaker

import os
import sys

# Add parent directory to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lake.database import Base, get_db, DATABASE_URL
from sqlalchemy.ext.asyncio import create_async_engine

# Derive test database url
if "/klarlens" in DATABASE_URL:
    TEST_DATABASE_URL = DATABASE_URL.replace("/klarlens", "/klarlens_test")
else:
    TEST_DATABASE_URL = DATABASE_URL

# Create isolated test database engine
test_engine_instance = create_async_engine(
    TEST_DATABASE_URL,
    echo=False,
    pool_pre_ping=True
)
from lake.models import Rubric, User
from pipeline.triage import llm_provider
from api.schemas import StageBEvaluation
from api.auth import get_current_user
from main import app

# Session-scoped event loop to prevent asyncpg "different loop" errors
@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()

# Create mock LLM provider globally for all tests to run offline and fast
@pytest.fixture(autouse=True)
def mock_llm_provider(monkeypatch):
    async def mock_get_embedding(text):
        # returns 384 dimensional simulated vector
        return [0.1] * 384
        
    async def mock_evaluate_email(email_body, rubric_prompt):
        return StageBEvaluation(
            category="Project Proposal / Lead",
            sender_intent="Sender wants to request a quote.",
            is_business_opportunity=True,
            urgency=4,
            summary="Sender is asking for a mobile application development quote.",
            suggested_action="Schedule discovery meeting.",
            confidence=0.95
        )
        
    async def mock_chat_stream(prompt):
        sim_response = "Mocked chat streaming response from LLM."
        for word in sim_response.split(" "):
            yield word + " "

    async def mock_generate_text(prompt):
        import re
        prompt_upper = prompt.upper()
        
        # Helper to extract the actual query part from prompt to avoid matching keywords in templates
        def get_query_text():
            lines = prompt.splitlines()
            for i, line in enumerate(lines):
                if "query:" in line.lower():
                    parts = line.split(":", 1)
                    if len(parts) > 1 and parts[1].strip():
                        return parts[1].strip().lower()
                    if i + 1 < len(lines) and lines[i+1].strip():
                        return lines[i+1].strip().lower()
            return prompt.lower()

        query_text = get_query_text()

        if "POSTGRESQL EXPERT" in prompt_upper:
            # SQL generator mock
            if "crm" in query_text:
                return "SELECT deal_stage, COUNT(*) FROM pool.crm_deals GROUP BY deal_stage;"
            return "SELECT category, COUNT(*) FROM pool.emails GROUP BY category;"
        
        if "INTENT CLASSIFIER" in prompt_upper:
            # Intent classifier mock
            # Check for words with word boundaries to avoid matching prefix substring e.g. summarize -> sum
            analytics_keywords = [
                r"\bcount\b", r"\bhow many\b", r"\baverage\b", r"\btotal\b", r"\bchart\b", 
                r"\bsum\b", r"\bavg\b", r"\btrend\b", r"\breceived per\b", r"\bdeals per\b"
            ]
            if any(re.search(pattern, query_text) for pattern in analytics_keywords):
                return "ANALYTICS"
            return "RETRIEVAL"
            
        if "UX AND BUSINESS" in prompt_upper:
            import json
            # Visualization classifier mock
            if "received per day" in query_text or "over time" in query_text:
                return json.dumps({
                    "type": "chart_line",
                    "config": {
                        "title": "Emails Trend",
                        "xKey": "day",
                        "yKey": "count"
                    }
                })
            if "total crm" in query_text or "average" in query_text or "total" in query_text:
                return json.dumps({
                    "type": "metric_value",
                    "config": {
                        "title": "Total deals",
                        "valueKey": "total_deals"
                    }
                })
            return json.dumps({
                "type": "chart_bar",
                "config": {
                    "title": "Mocked LLM Chart",
                    "xKey": "category",
                    "yKey": "count"
                }
            })
        return "mocked response"
            
    monkeypatch.setattr(llm_provider, "get_embedding", mock_get_embedding)
    monkeypatch.setattr(llm_provider, "evaluate_email", mock_evaluate_email)
    monkeypatch.setattr(llm_provider, "chat_stream", mock_chat_stream)
    monkeypatch.setattr(llm_provider, "generate_text", mock_generate_text)


# Bypass WebSocket handshake auth (which reads from a separate DB session) so WS
# tests connect without a real token, mirroring the REST get_current_user override.
@pytest.fixture(autouse=True)
def bypass_ws_auth(monkeypatch):
    async def _allow(token, db):
        return User(email="ws-test@klarlens.local", hashed_password="x", is_active=True, is_admin=True)
    monkeypatch.setattr("api.websocket.authenticate_ws_token", _allow)


# Keep OAuth tests hermetic: ignore any real Google credentials present in the
# developer's local .env so the Google flow exercises its deterministic mock path.
@pytest.fixture(autouse=True)
def hermetic_google_oauth(monkeypatch):
    from config import settings
    monkeypatch.setattr(settings, "google_client_id", "")
    monkeypatch.setattr(settings, "google_client_secret", "")


# Async database setup fixture
@pytest_asyncio.fixture(scope="session")
async def test_engine():
    # Dispose pool to bind connections to session loop
    await test_engine_instance.dispose()
    # Make sure target database schemas are ready
    async with test_engine_instance.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS raw;"))
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS pool;"))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))
        await conn.run_sync(Base.metadata.create_all)
    yield test_engine_instance

# Transactional rollback session fixture
@pytest_asyncio.fixture
async def db_session(test_engine):
    # Dispose pool to bind connections to current test case loop
    await test_engine.dispose()
    async with test_engine.connect() as connection:
        transaction = await connection.begin()
        
        # Create transactional session factory
        Session = async_sessionmaker(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint"
        )
        
        async with Session() as session:
            # Seed active test rubric if none exists
            result = await session.execute(select(Rubric).where(Rubric.is_active == True))
            if not result.scalars().first():
                test_rubric = Rubric(
                    name="Default Test Rubric",
                    categories=[
                        {"name": "Project Proposal / Lead", "description": "Requests for quotes (RFQs)"},
                        {"name": "Newsletter / Digest", "description": "Promotional digests"}
                    ],
                    opportunity_definition="An email is a project opportunity if it asks for quotes.",
                    is_active=True
                )
                session.add(test_rubric)
                await session.flush()
                
            yield session
            
        await transaction.rollback()

# Async client for FastAPI HTTP endpoints
@pytest_asyncio.fixture
async def async_client(db_session):
    async def _get_db_override():
        yield db_session

    # Bypass JWT auth for endpoint tests by injecting a stub authenticated user.
    def _current_user_override():
        return User(email="test@klarlens.local", hashed_password="x", is_active=True, is_admin=True)

    app.dependency_overrides[get_db] = _get_db_override
    app.dependency_overrides[get_current_user] = _current_user_override

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac

    app.dependency_overrides.clear()

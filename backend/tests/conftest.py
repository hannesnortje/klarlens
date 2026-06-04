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
from lake.models import Rubric
from pipeline.triage import llm_provider
from api.schemas import StageBEvaluation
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
            
    monkeypatch.setattr(llm_provider, "get_embedding", mock_get_embedding)
    monkeypatch.setattr(llm_provider, "evaluate_email", mock_evaluate_email)
    monkeypatch.setattr(llm_provider, "chat_stream", mock_chat_stream)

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
        
    app.dependency_overrides[get_db] = _get_db_override
    
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
        
    app.dependency_overrides.clear()

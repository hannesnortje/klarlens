import os
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from typing import List
from uuid import UUID
from rq import Queue
from redis import Redis

from lake.database import get_db
from lake.models import DataSourceConfig
from api.schemas import DataSourceConfigCreate, DataSourceConfigResponse

# Google OAuth imports
from google_auth_oauthlib.flow import Flow

router = APIRouter(prefix="/sources", tags=["Sources"])

# Redis queue
redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
redis_conn = Redis.from_url(redis_url)
task_queue = Queue("backlog", connection=redis_conn)

# Helper to get google client config from environment
def get_google_client_config():
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET")
    redirect_uri = os.getenv("GOOGLE_REDIRECT_URI", "http://localhost:8080/api/v1/sources/oauth/google/callback")
    
    if not client_id or not client_secret:
        return None
        
    return {
        "web": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [redirect_uri]
        }
    }

@router.get("/", response_model=List[DataSourceConfigResponse])
async def list_sources(db: AsyncSession = Depends(get_db)):
    """List all configured ingestion data sources."""
    stmt = select(DataSourceConfig).order_by(DataSourceConfig.created_at)
    res = await db.execute(stmt)
    return res.scalars().all()

@router.post("/", response_model=DataSourceConfigResponse, status_code=status.HTTP_201_CREATED)
async def create_source(payload: DataSourceConfigCreate, db: AsyncSession = Depends(get_db)):
    """Create a new data source configuration (IMAP, Apple Mail, or Gmail API manually)."""
    source = DataSourceConfig(
        name=payload.name,
        source_type=payload.source_type,
        config=payload.config,
        credentials=payload.credentials,
        is_active=True
    )
    db.add(source)
    await db.commit()
    await db.refresh(source)
    return source

@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_source(source_id: UUID, db: AsyncSession = Depends(get_db)):
    """Delete a data source configuration."""
    stmt = select(DataSourceConfig).where(DataSourceConfig.id == source_id)
    res = await db.execute(stmt)
    source = res.scalar_one_or_none()
    if not source:
        raise HTTPException(status_code=404, detail="Data source config not found")
        
    await db.delete(source)
    await db.commit()
    return None

@router.post("/{source_id}/sync", status_code=status.HTTP_202_ACCEPTED)
async def trigger_source_sync(source_id: UUID, db: AsyncSession = Depends(get_db)):
    """Trigger background email ingestion sync for the specified source."""
    stmt = select(DataSourceConfig).where(DataSourceConfig.id == source_id)
    res = await db.execute(stmt)
    source = res.scalar_one_or_none()
    if not source:
        raise HTTPException(status_code=404, detail="Data source config not found")
        
    # Enqueue task in background worker queue
    # Importing dynamically to avoid circular import loops
    from jobs.tasks import run_source_sync_task
    
    job_id = str(uuid.uuid4())
    task_queue.enqueue(
        run_source_sync_task,
        job_id,
        str(source_id)
    )
    
    return {"job_id": job_id, "status": "sync_enqueued"}

# --- Google OAuth Flow ---

@router.get("/oauth/google/login")
async def google_oauth_login():
    """Generates the authorization URL and redirects the user to Google Auth screen."""
    client_config = get_google_client_config()
    redirect_uri = os.getenv("GOOGLE_REDIRECT_URI", "http://localhost:8080/api/v1/sources/oauth/google/callback")
    
    if not client_config:
        # Mock mode fallback if no google credentials set
        print("GOOGLE_CLIENT_ID or SECRET not set. Running in Google OAuth MOCK flow.")
        mock_callback_url = f"{redirect_uri}?code=mock_oauth_code_xyz&state=mock_state"
        return RedirectResponse(url=mock_callback_url)

    flow = Flow.from_client_config(
        client_config,
        scopes=["https://www.googleapis.com/auth/gmail.readonly"],
        autogenerate_code_verifier=False
    )
    flow.redirect_uri = redirect_uri
    
    authorization_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent"
    )
    
    return RedirectResponse(url=authorization_url)

@router.get("/oauth/google/callback")
async def google_oauth_callback(
    code: str = Query(...),
    state: str = Query(None),
    db: AsyncSession = Depends(get_db)
):
    """Callback receiver that exchanges the code for tokens and saves config."""
    redirect_uri = os.getenv("GOOGLE_REDIRECT_URI", "http://localhost:8080/api/v1/sources/oauth/google/callback")
    frontend_redirect_host = os.getenv("FRONTEND_URL", "http://localhost:5173")
    
    if code == "mock_oauth_code_xyz":
        # Create a mock source configuration for testing
        mock_token_info = {
            "access_token": "mock_access_token_123",
            "refresh_token": "mock_refresh_token_456",
            "token_uri": "https://oauth2.googleapis.com/token",
            "client_id": "mock_client_id",
            "client_secret": "mock_client_secret",
            "scopes": ["https://www.googleapis.com/auth/gmail.readonly"],
            "expiry": "2030-01-01T00:00:00Z"
        }
        
        # Save mock credentials to DB
        source = DataSourceConfig(
            name="Gmail Demo Sync",
            source_type="gmail_api",
            config={"folder": "INBOX"},
            credentials=mock_token_info,
            is_active=True
        )
        db.add(source)
        await db.commit()
        
        return RedirectResponse(url=f"{frontend_redirect_host}/?tab=sources&sync=success")
        
    client_config = get_google_client_config()
    if not client_config:
        raise HTTPException(status_code=400, detail="Google client credentials not configured")

    flow = Flow.from_client_config(
        client_config,
        scopes=["https://www.googleapis.com/auth/gmail.readonly"],
        autogenerate_code_verifier=False
    )
    flow.redirect_uri = redirect_uri
    
    try:
        flow.fetch_token(code=code)
        creds = flow.credentials
        
        token_info = {
            "access_token": creds.token,
            "refresh_token": creds.refresh_token,
            "token_uri": creds.token_uri,
            "client_id": creds.client_id,
            "client_secret": creds.client_secret,
            "scopes": creds.scopes,
            "expiry": creds.expiry.isoformat() if creds.expiry else None
        }
        
        # Save credentials as a new data source
        source = DataSourceConfig(
            name=f"Gmail Sync ({creds.client_id[:10]}...)",
            source_type="gmail_api",
            config={"folder": "INBOX"},
            credentials=token_info,
            is_active=True
        )
        db.add(source)
        await db.commit()
        
        return RedirectResponse(url=f"{frontend_redirect_host}/?tab=sources&sync=success")
    except Exception as e:
        print(f"Failed to exchange Google OAuth code: {e}")
        return RedirectResponse(url=f"{frontend_redirect_host}/?tab=sources&sync=failed")

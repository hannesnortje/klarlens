import uuid
import logging
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from typing import List, Optional
from uuid import UUID
from rq import Queue
from redis import Redis

from config import settings
from lake.database import get_db
from lake.models import DataSourceConfig, RawEmail
from api.auth import get_current_user
from api.schemas import DataSourceConfigCreate, DataSourceConfigResponse, SyncTriggerRequest
from gateway.crypto import encrypt_json

# Google OAuth imports
from google_auth_oauthlib.flow import Flow

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/sources", tags=["Sources"])

# Routes that manage source data require authentication. The OAuth browser-redirect
# routes below are intentionally excluded (a redirect cannot carry a Bearer header).
auth_required = [Depends(get_current_user)]

# Redis (task queue + short-lived PKCE verifier store)
redis_conn = Redis.from_url(settings.redis_url)
task_queue = Queue("backlog", connection=redis_conn)

GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
PKCE_TTL_SECONDS = 600


def get_google_client_config():
    """Build the Google OAuth client config from settings, or None if unconfigured."""
    if not settings.google_client_id or not settings.google_client_secret:
        return None
    return {
        "web": {
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [settings.google_redirect_uri],
        }
    }


@router.get("/", response_model=List[DataSourceConfigResponse], dependencies=auth_required)
async def list_sources(db: AsyncSession = Depends(get_db)):
    """List all configured ingestion data sources, with their unprocessed-email counts."""
    stmt = select(DataSourceConfig).order_by(DataSourceConfig.created_at)
    res = await db.execute(stmt)
    sources = res.scalars().all()

    counts_stmt = (
        select(RawEmail.source_id, func.count())
        .where(RawEmail.status == "unprocessed")
        .group_by(RawEmail.source_id)
    )
    counts = {row[0]: row[1] for row in (await db.execute(counts_stmt)).all()}

    out = []
    for source in sources:
        item = DataSourceConfigResponse.model_validate(source)
        item.unprocessed_count = counts.get(str(source.id), 0)
        out.append(item)
    return out


@router.post("/", response_model=DataSourceConfigResponse, status_code=status.HTTP_201_CREATED, dependencies=auth_required)
async def create_source(payload: DataSourceConfigCreate, db: AsyncSession = Depends(get_db)):
    """Create a new data source configuration (IMAP, Apple Mail, or Gmail API manually)."""
    source = DataSourceConfig(
        name=payload.name,
        source_type=payload.source_type,
        config=payload.config,
        # Encrypt secrets at rest (passwords / OAuth tokens) before they touch the DB.
        credentials=encrypt_json(payload.credentials) if payload.credentials else None,
        is_active=True,
    )
    db.add(source)
    await db.commit()
    await db.refresh(source)
    return source


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=auth_required)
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


@router.post("/{source_id}/sync", status_code=status.HTTP_202_ACCEPTED, dependencies=auth_required)
async def trigger_source_sync(
    source_id: UUID,
    payload: Optional[SyncTriggerRequest] = None,
    db: AsyncSession = Depends(get_db),
):
    """Trigger background email ingestion for the specified source.

    Without a body this is the classic incremental sync. With
    {"mode": "backfill"} the full mailbox history is imported in batches,
    optionally capped by max_emails and with AI analysis deferred (analyze=false).
    """
    stmt = select(DataSourceConfig).where(DataSourceConfig.id == source_id)
    res = await db.execute(stmt)
    source = res.scalar_one_or_none()
    if not source:
        raise HTTPException(status_code=404, detail="Data source config not found")

    # Importing dynamically to avoid circular import loops
    from jobs.tasks import run_source_sync_task

    opts = payload or SyncTriggerRequest()
    job_id = str(uuid.uuid4())
    # A history import can run far longer than RQ's 180s default timeout.
    job_timeout = 2 * 60 * 60 if opts.mode == "backfill" else 15 * 60
    task_queue.enqueue(
        run_source_sync_task,
        job_id,
        str(source_id),
        opts.mode,
        opts.max_emails,
        opts.analyze,
        job_timeout=job_timeout,
    )

    return {"job_id": job_id, "status": "sync_enqueued", "mode": opts.mode}


@router.post("/{source_id}/process-unprocessed", status_code=status.HTTP_202_ACCEPTED, dependencies=auth_required)
async def process_unprocessed(source_id: UUID, db: AsyncSession = Depends(get_db)):
    """Enqueue AI pipeline processing for this source's raw-lake emails that were
    imported without analysis (e.g. a backfill with analyze=false).

    Runs as a tracked, cancellable batch: progress streams to /ws/jobs/{job_id},
    and POST /jobs/{job_id}/cancel makes the remaining queued tasks no-ops."""
    stmt = select(DataSourceConfig).where(DataSourceConfig.id == source_id)
    res = await db.execute(stmt)
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Data source config not found")

    from jobs.tasks import process_email_task, BATCH_KEY_TTL_SECONDS
    from api.websocket import publish_ws_message

    ids_stmt = select(RawEmail.id).where(
        RawEmail.source_id == str(source_id),
        RawEmail.status == "unprocessed",
    )
    raw_ids = (await db.execute(ids_stmt)).scalars().all()

    job_id = str(uuid.uuid4())
    if raw_ids:
        # Register the batch total so the workers' shared counters can report
        # progress and publish the final completed/cancelled status.
        redis_conn.setex(f"job_total_{job_id}", BATCH_KEY_TTL_SECONDS, len(raw_ids))
        for raw_id in raw_ids:
            task_queue.enqueue(process_email_task, str(raw_id), job_id)
        publish_ws_message(f"job_{job_id}", {
            "status": "started",
            "progress": 0,
            "message": f"Queued {len(raw_ids)} emails for AI analysis..."
        })

    return {"enqueued": len(raw_ids), "job_id": job_id}


# --- Google OAuth Flow (PKCE-enabled) ---

@router.get("/oauth/google/login")
async def google_oauth_login():
    """Generate the authorization URL and redirect the user to Google's consent screen."""
    client_config = get_google_client_config()
    redirect_uri = settings.google_redirect_uri

    if not client_config:
        # Mock mode fallback if no google credentials set
        logger.info("GOOGLE_CLIENT_ID/SECRET not set. Running Google OAuth MOCK flow.")
        mock_callback_url = f"{redirect_uri}?code=mock_oauth_code_xyz&state=mock_state"
        return RedirectResponse(url=mock_callback_url)

    flow = Flow.from_client_config(
        client_config,
        scopes=GMAIL_SCOPES,
        autogenerate_code_verifier=True,  # PKCE
    )
    flow.redirect_uri = redirect_uri

    authorization_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )

    # Persist the PKCE code_verifier keyed by `state` so the callback (a separate
    # request) can complete the exchange.
    redis_conn.setex(f"oauth_pkce:{state}", PKCE_TTL_SECONDS, flow.code_verifier)

    return RedirectResponse(url=authorization_url)


@router.get("/oauth/google/callback")
async def google_oauth_callback(
    code: str = Query(...),
    state: str = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Callback receiver that exchanges the code for tokens and saves config."""
    frontend_redirect_host = settings.frontend_url

    if code == "mock_oauth_code_xyz":
        mock_token_info = {
            "access_token": "mock_access_token_123",
            "refresh_token": "mock_refresh_token_456",
            "token_uri": "https://oauth2.googleapis.com/token",
            "client_id": "mock_client_id",
            "client_secret": "mock_client_secret",
            "scopes": GMAIL_SCOPES,
            "expiry": "2030-01-01T00:00:00Z",
        }
        source = DataSourceConfig(
            name="Gmail Demo Sync",
            source_type="gmail_api",
            config={"folder": "INBOX"},
            credentials=encrypt_json(mock_token_info),
            is_active=True,
        )
        db.add(source)
        await db.commit()
        return RedirectResponse(url=f"{frontend_redirect_host}/?tab=sources&sync=success")

    client_config = get_google_client_config()
    if not client_config:
        raise HTTPException(status_code=400, detail="Google client credentials not configured")

    # Recover the PKCE verifier stashed during login.
    code_verifier = None
    if state:
        stored = redis_conn.get(f"oauth_pkce:{state}")
        if stored:
            code_verifier = stored.decode() if isinstance(stored, bytes) else stored
            redis_conn.delete(f"oauth_pkce:{state}")

    flow = Flow.from_client_config(
        client_config,
        scopes=GMAIL_SCOPES,
        autogenerate_code_verifier=False,
    )
    flow.redirect_uri = settings.google_redirect_uri
    if code_verifier:
        flow.code_verifier = code_verifier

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
            "expiry": creds.expiry.isoformat() if creds.expiry else None,
        }

        source = DataSourceConfig(
            name=f"Gmail Sync ({creds.client_id[:10]}...)",
            source_type="gmail_api",
            config={"folder": "INBOX"},
            credentials=encrypt_json(token_info),
            is_active=True,
        )
        db.add(source)
        await db.commit()

        return RedirectResponse(url=f"{frontend_redirect_host}/?tab=sources&sync=success")
    except Exception as e:
        logger.error("Failed to exchange Google OAuth code: %s", e)
        return RedirectResponse(url=f"{frontend_redirect_host}/?tab=sources&sync=failed")

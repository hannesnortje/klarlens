from fastapi import APIRouter, Query, BackgroundTasks, status
from pydantic import BaseModel, Field
from typing import Optional
import uuid
from rq import Queue
from redis import Redis

from config import settings
from jobs.tasks import ingest_emails_task

router = APIRouter(prefix="/jobs", tags=["Jobs"])

# Redis Connection for task enqueuing
redis_conn = Redis.from_url(settings.redis_url)
task_queue = Queue("backlog", connection=redis_conn)

# How long a cancel request stays valid; matches the longest job timeout.
CANCEL_FLAG_TTL_SECONDS = 2 * 60 * 60

class IngestJobRequest(BaseModel):
    limit: int = Field(default=50, ge=1, le=500)
    imap_host: Optional[str] = None
    imap_port: Optional[int] = 993
    username: Optional[str] = None
    password: Optional[str] = None

class IngestJobResponse(BaseModel):
    job_id: str
    status: str
    is_simulation: bool

@router.post("/ingest", response_model=IngestJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def trigger_ingest_job(payload: IngestJobRequest):
    """
    Trigger a background task that connects to IMAP, pulls emails, and queues them 
    for classification. If no IMAP host is provided, runs in simulated demo mode.
    """
    job_id = str(uuid.uuid4())
    
    # Check if this is a simulation run
    is_simulation = not payload.imap_host or "example" in payload.imap_host or "your-" in payload.imap_host

    # Enqueue in Redis Queue
    task_queue.enqueue(
        ingest_emails_task,
        job_id,
        payload.limit,
        payload.imap_host,
        payload.imap_port,
        payload.username,
        payload.password
    )

    return IngestJobResponse(
        job_id=job_id,
        status="enqueued",
        is_simulation=is_simulation
    )


@router.post("/{job_id}/cancel", status_code=status.HTTP_202_ACCEPTED)
async def cancel_job(job_id: str):
    """Request cancellation of a running sync/backfill job.

    Sets a Redis flag that the batch loop in jobs.tasks checks between batches;
    the job stops cleanly, keeping already-ingested batches.
    """
    redis_conn.setex(f"job_cancel_{job_id}", CANCEL_FLAG_TTL_SECONDS, 1)
    return {"job_id": job_id, "status": "cancel_requested"}

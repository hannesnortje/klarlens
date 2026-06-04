from fastapi import APIRouter, Query, BackgroundTasks, status
from pydantic import BaseModel, Field
from typing import Optional
import uuid
import os
from rq import Queue
from redis import Redis

from jobs.tasks import ingest_emails_task

router = APIRouter(prefix="/jobs", tags=["Jobs"])

# Redis Connection for task enqueuing
redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
redis_conn = Redis.from_url(redis_url)
task_queue = Queue("backlog", connection=redis_conn)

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

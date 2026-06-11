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
    """Request cancellation of a running sync/backfill/analysis job.

    Sets a Redis flag that the fetch batch loop and per-email analysis tasks
    check, then sweeps still-queued analysis tasks belonging to this job out of
    the queue entirely — a worker takes seconds of import overhead even to
    no-op a task, so leaving thousands queued would stall the worker for hours.
    """
    from rq.job import Job

    redis_conn.setex(f"job_cancel_{job_id}", CANCEL_FLAG_TTL_SECONDS, 1)

    # Best-effort dequeue of this job's queued tasks (in-flight ones finish and
    # are counted by the worker; queued ones are removed here).
    dequeued = 0
    for rq_job_id in task_queue.get_job_ids():
        try:
            rq_job = Job.fetch(rq_job_id, connection=redis_conn)
            if job_id in (rq_job.args or ()):
                rq_job.cancel()
                dequeued += 1
        except Exception:
            continue

    # Tracked analysis batches count toward a registered total; removing queued
    # tasks means the workers alone can no longer reach it, so settle the
    # accounting (and the final WS status) here.
    total_key = f"job_total_{job_id}"
    if dequeued and redis_conn.exists(total_key):
        from api.websocket import publish_ws_message

        new_total = redis_conn.decrby(total_key, dequeued)
        done = int(redis_conn.get(f"job_done_{job_id}") or 0)
        skipped = int(redis_conn.get(f"job_skipped_{job_id}") or 0)
        if done >= new_total:
            publish_ws_message(f"job_{job_id}", {
                "status": "cancelled",
                "progress": 100,
                "message": f"Analysis cancelled: {done - skipped} emails analysed, {skipped + dequeued} skipped."
            })

    return {"job_id": job_id, "status": "cancel_requested", "dequeued": dequeued}

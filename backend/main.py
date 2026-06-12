import asyncio
import logging
from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from config import settings
from api.auth import get_current_user
from lake.init_db import init_db
from api.router_auth import router as auth_router
from api.router_emails import router as emails_router
from api.router_rubrics import router as rubrics_router
from api.router_jobs import router as jobs_router
from api.websocket import router as ws_router, listen_to_redis_pubsub
from api.router_metrics import router as metrics_router
from api.router_settings import router as settings_router
from api.router_crm import router as crm_router
from api.router_sources import router as sources_router

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 1. Initialize database schemas, vector extensions, and tables on startup
    try:
        await init_db()
    except Exception as e:
        print(f"Failed to initialize database: {e}")

    # 2. Launch background task to listen to Redis Pub/Sub WS notifications
    pubsub_task = asyncio.create_task(listen_to_redis_pubsub())
    
    yield
    
    # 3. Clean up tasks on shutdown
    pubsub_task.cancel()
    try:
        await pubsub_task
    except asyncio.CancelledError:
        pass

app = FastAPI(
    title="klarlens API",
    description="Privacy-first Business Intelligence platform backend",
    version="0.1.0",
    lifespan=lifespan
)

# Configure CORS. Origins come from settings (comma-separated CORS_ORIGINS env in prod).
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

# Routes that require a valid JWT. The auth router stays public (login), and the
# sources router enforces auth per-route so the Google OAuth browser redirects
# (which cannot carry a Bearer header) remain reachable.
protected = [Depends(get_current_user)]

app.include_router(auth_router, prefix="/api/v1")
app.include_router(emails_router, prefix="/api/v1", dependencies=protected)
app.include_router(rubrics_router, prefix="/api/v1", dependencies=protected)
app.include_router(jobs_router, prefix="/api/v1", dependencies=protected)
app.include_router(metrics_router, prefix="/api/v1", dependencies=protected)
app.include_router(crm_router, prefix="/api/v1", dependencies=protected)
app.include_router(sources_router, prefix="/api/v1")
app.include_router(settings_router, prefix="/api/v1")

# Register WebSockets Router (auth handshake performed inside each endpoint)
app.include_router(ws_router)

@app.get("/")
async def root():
    return {"message": "klarlens API is online", "status": "active"}

@app.get("/health")
async def health():
    return {"status": "ok"}

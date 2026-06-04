import asyncio
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from lake.init_db import init_db
from api.router_emails import router as emails_router
from api.router_rubrics import router as rubrics_router
from api.router_jobs import router as jobs_router
from api.websocket import router as ws_router, listen_to_redis_pubsub
from api.router_metrics import router as metrics_router
from api.router_crm import router as crm_router
from api.router_sources import router as sources_router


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

# Configure CORS for local frontend development (Vite runs on port 5173 by default)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8080"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register API Routers under /api/v1
app.include_router(emails_router, prefix="/api/v1")
app.include_router(rubrics_router, prefix="/api/v1")
app.include_router(jobs_router, prefix="/api/v1")
app.include_router(metrics_router, prefix="/api/v1")
app.include_router(crm_router, prefix="/api/v1")
app.include_router(sources_router, prefix="/api/v1")

# Register WebSockets Router
app.include_router(ws_router)

@app.get("/")
async def root():
    return {"message": "klarlens API is online", "status": "active"}

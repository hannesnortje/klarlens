import json
import logging
import asyncio
import redis
import redis.asyncio as aioredis
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status
from typing import Dict, List, Set
from uuid import UUID

from config import settings
from lake.database import AsyncSessionLocal
from api.auth import authenticate_ws_token
from pipeline.retrieval import hybrid_retrieve_emails

logger = logging.getLogger(__name__)
from pipeline.triage import llm_provider, pii_gateway
from providers.llm import get_llm_mode
from gateway.pii import EphemeralPIIScope
from pipeline.analytics import (
    route_user_intent,
    generate_sql_query,
    is_sql_safe,
    execute_readonly_query,
    determine_visualization
)

class ConnectionManager:
    """
    Manages active WebSocket connections for inbox updates and job progress monitoring.
    """
    def __init__(self):
        # Maps topic -> set of WebSocket connections
        self.active_connections: Dict[str, Set[WebSocket]] = {}

    async def connect(self, websocket: WebSocket, topic: str):
        await websocket.accept()
        if topic not in self.active_connections:
            self.active_connections[topic] = set()
        self.active_connections[topic].add(websocket)
        logger.debug("WS Client connected to topic: %s. Total clients: %d", topic, len(self.active_connections[topic]))

    def disconnect(self, websocket: WebSocket, topic: str):
        if topic in self.active_connections:
            self.active_connections[topic].discard(websocket)
            if not self.active_connections[topic]:
                del self.active_connections[topic]
        logger.debug("WS Client disconnected from topic: %s", topic)

    async def send_personal_message(self, message: dict, websocket: WebSocket):
        await websocket.send_json(message)

    async def broadcast(self, message: dict, topic: str):
        """Broadcast JSON message to all clients listening on a specific topic."""
        if topic in self.active_connections:
            dead_connections = set()
            for connection in self.active_connections[topic]:
                try:
                    await connection.send_json(message)
                except Exception:
                    dead_connections.add(connection)
            
            # Clean up dead connections
            for conn in dead_connections:
                self.disconnect(conn, topic)


# Global connection manager instance
manager = ConnectionManager()

# Synchronous broadcast publisher (used by RQ workers to send progress)
def publish_ws_message(topic: str, message: dict):
    try:
        r = redis.from_url(settings.redis_url)
        payload = json.dumps({"topic": topic, "message": message})
        r.publish("klarlens_ws_broadcast", payload)
    except Exception:
        logger.exception("Failed to publish WS message over Redis")


# Asynchronous listener running in FastAPI background task
async def listen_to_redis_pubsub():
    r = aioredis.from_url(settings.redis_url)
    pubsub = r.pubsub()
    await pubsub.subscribe("klarlens_ws_broadcast")
    logger.info("FastAPI listening to Redis Pub/Sub channel 'klarlens_ws_broadcast'...")
    
    try:
        while True:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if message:
                try:
                    data = json.loads(message["data"])
                    topic = data.get("topic")
                    msg = data.get("message")
                    if topic and msg:
                        await manager.broadcast(msg, topic)
                except Exception:
                    logger.exception("Error parsing Redis WS message")
            await asyncio.sleep(0.05)
    except asyncio.CancelledError:
        logger.info("Redis Pub/Sub WS listener cancelled.")
    except Exception:
        logger.exception("Error in Redis pub/sub WS subscriber loop")
        await asyncio.sleep(5.0)
        asyncio.create_task(listen_to_redis_pubsub())


router = APIRouter(prefix="/ws", tags=["WebSockets"])


async def _ws_authenticate(websocket: WebSocket) -> bool:
    """Validate the `token` query param during the WS handshake.

    Returns True if authenticated; otherwise closes the socket and returns False.
    """
    token = websocket.query_params.get("token")
    async with AsyncSessionLocal() as session:
        user = await authenticate_ws_token(token, session)
    if user is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return False
    return True


@router.websocket("/inbox")
async def websocket_inbox(websocket: WebSocket):
    """
    WebSocket endpoint for live inbox updates (new email notifications).
    """
    if not await _ws_authenticate(websocket):
        return
    topic = "inbox"
    await manager.connect(websocket, topic)
    try:
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        manager.disconnect(websocket, topic)


@router.websocket("/jobs/{job_id}")
async def websocket_jobs(websocket: WebSocket, job_id: str):
    """
    WebSocket endpoint to subscribe to the progress updates of a specific backlog job.
    """
    if not await _ws_authenticate(websocket):
        return
    topic = f"job_{job_id}"
    await manager.connect(websocket, topic)
    try:
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        manager.disconnect(websocket, topic)


@router.websocket("/chat")
async def websocket_chat(websocket: WebSocket):
    """
    WebSocket endpoint for real-time streaming RAG & BI chat sessions.
    Queries pool emails/CRM deals or executes read-only SQL queries based on intent.
    """
    token = websocket.query_params.get("token")
    async with AsyncSessionLocal() as session:
        user = await authenticate_ws_token(token, session)
    if user is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    await websocket.accept()
    logger.debug("WS Client connected to Chat session.")
    try:
        while True:
            data = await websocket.receive_json()
            query_text = data.get("message", "")
            
            if not query_text.strip():
                continue

            # In online/hybrid mode, nothing raw may leave the machine: the
            # question (and, per branch, retrieved sources or result rows) are
            # anonymised through one shared per-request scope, and LLM outputs
            # are re-hydrated before reaching the user or the local database.
            # Local mode sends raw text — the LLM runs on this machine.
            scope = EphemeralPIIScope(pii_gateway) if get_llm_mode() != "local" else None
            safe_question = scope.anonymize(query_text) if scope else query_text

            # Classify user intent (LLM call → anonymised question)
            intent = await route_user_intent(safe_question)

            if intent == "ANALYTICS":
                # 1. Generate SQL from the anonymised question, then re-hydrate
                # the SQL locally so WHERE clauses match the real data.
                sql = await generate_sql_query(safe_question)
                if scope:
                    sql = scope.deanonymize(sql)

                # 2. Verify SQL safety
                if not is_sql_safe(sql):
                    await websocket.send_json({
                        "event": "token",
                        "text": f"I generated a query but it was flagged as unsafe or referenced tables outside of my sandbox.\n\nQuery generated:\n`{sql}`"
                    })
                    await websocket.send_json({
                        "event": "done",
                        "citations": []
                    })
                    continue

                # 3. Stream a short reasoning text to the user
                reasoning = f"Executing query to fetch the requested analytics:\n`{sql}`\n\n"
                for word in reasoning.split(" "):
                    await websocket.send_json({
                        "event": "token",
                        "text": word + " "
                    })
                    await asyncio.sleep(0.01)

                # 4. Execute SQL (local Postgres — raw values are fine here)
                try:
                    async with AsyncSessionLocal() as session:
                        rows = await execute_readonly_query(sql, session)

                    columns = list(rows[0].keys()) if rows else []

                    # 5. Determine visualization layout. Only rows[:3] reach the
                    # LLM prompt, so scrub the string values of exactly those
                    # rows; the rest stay raw for the rule-based fallback.
                    if scope and rows:
                        safe_sample = [
                            {k: scope.anonymize(v) if isinstance(v, str) else v for k, v in row.items()}
                            for row in rows[:3]
                        ]
                        vis_rows = safe_sample + rows[3:]
                    else:
                        vis_rows = rows
                    vis_decision = await determine_visualization(safe_question, columns, vis_rows)

                    # Re-hydrate any tokens the LLM echoed into the chart config
                    # (titles/labels) — these are shown to the user.
                    if scope:
                        vis_decision["config"] = {
                            k: scope.deanonymize(v) if isinstance(v, str) else v
                            for k, v in (vis_decision.get("config") or {}).items()
                        }

                    # 6. Stream final analytics payload (browser-only: raw rows)
                    await websocket.send_json({
                        "event": "analytics",
                        "sql": sql,
                        "visualization": vis_decision["type"],
                        "config": vis_decision["config"],
                        "data": rows
                    })
                except Exception as e:
                    err_msg = f"Failed to execute database query: {str(e)}"
                    await websocket.send_json({
                        "event": "token",
                        "text": f"\n\nAn error occurred while executing the query: {err_msg}"
                    })

                await websocket.send_json({
                    "event": "done",
                    "citations": []
                })

            else: # RETRIEVAL

                # Perform Hybrid Search Retrieval over parsed opportunities.
                # FTS runs locally in Postgres, so the raw question is safe
                # there (exact name search keeps working); only the embedding
                # API call gets the anonymised text.
                async with AsyncSessionLocal() as session:
                    sources = await hybrid_retrieve_emails(
                        query_text, session, limit=3, embedding_text=safe_question
                    )

                if sources:
                    context_blocks = []
                    for idx, src in enumerate(sources):
                        # Bound the per-source context (keeps the prompt sane and
                        # caps the per-request NER cost on huge newsletter bodies)
                        body_excerpt = (src['cleaned_body'] or "")[:4000]
                        sender = scope.anonymize(src['sender']) if scope else src['sender']
                        subject = scope.anonymize(src['subject']) if scope else src['subject']
                        content = scope.anonymize(body_excerpt) if scope else body_excerpt
                        context_blocks.append(
                            f"Source [{idx + 1}]:\n"
                            f"From: {sender}\n"
                            f"Subject: {subject}\n"
                            f"Content: {content}\n"
                        )
                    context_str = "\n---\n".join(context_blocks)

                    prompt = f"""
You are a helpful business intelligence assistant for klarlens.
Answer the user's question: "{safe_question}" based STRICTLY on the email source contexts below.
Provide a clear, professional answer.
You must cite the sources using the numeric tokens like [1], [2] when referencing information.
Do not make up facts or include information that is not in the context.

### SOURCE CONTEXTS:
{context_str}
"""
                else:
                    prompt = f"""
You are a helpful business intelligence assistant for klarlens.
The user is asking: "{safe_question}".
Tell the user politely that no relevant email records were found in their processed opportunities to answer this question.
"""

                # Safe to log at debug: with a scope the prompt is anonymised
                logger.debug("Chat prompt (mode=%s): %s", get_llm_mode(), prompt[:1000])

                # Stream chat tokens; with a scope active, placeholders are
                # re-hydrated on the fly so the user sees real names live.
                full_answer_parts = []
                token_stream = llm_provider.chat_stream(prompt)
                if scope:
                    token_stream = scope.rehydrate_stream(token_stream)
                async for token in token_stream:
                    full_answer_parts.append(token)
                    await websocket.send_json({
                        "event": "token",
                        "text": token
                    })

                # Stream citation metadata at completion of the response.
                # Citations go only to the user's browser (never the LLM), so
                # they stay raw. full_text is the safety-net final answer: one
                # more deanonymize pass catches any token the incremental
                # rehydrator might have missed (idempotent otherwise).
                full_answer = "".join(full_answer_parts)
                if scope:
                    full_answer = scope.deanonymize(full_answer)
                await websocket.send_json({
                    "event": "done",
                    "full_text": full_answer,
                    "citations": [
                        {
                            "id": src["id"],
                            "subject": src["subject"],
                            "sender": src["sender"]
                        }
                        for src in sources
                    ]
                })
                
    except WebSocketDisconnect:
        logger.debug("WS Client disconnected from Chat session.")
    except Exception:
        logger.exception("Error in WebSocket Chat")

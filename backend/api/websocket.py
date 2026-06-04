import os
import json
import asyncio
import redis
import redis.asyncio as aioredis
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status
from typing import Dict, List, Set
from uuid import UUID

from lake.database import AsyncSessionLocal
from pipeline.retrieval import hybrid_retrieve_emails
from pipeline.triage import llm_provider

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
        print(f"WS Client connected to topic: {topic}. Total clients: {len(self.active_connections[topic])}")

    def disconnect(self, websocket: WebSocket, topic: str):
        if topic in self.active_connections:
            self.active_connections[topic].discard(websocket)
            if not self.active_connections[topic]:
                del self.active_connections[topic]
        print(f"WS Client disconnected from topic: {topic}")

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
        redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
        r = redis.from_url(redis_url)
        payload = json.dumps({"topic": topic, "message": message})
        r.publish("klarlens_ws_broadcast", payload)
    except Exception as e:
        print(f"Failed to publish WS message over Redis: {e}")


# Asynchronous listener running in FastAPI background task
async def listen_to_redis_pubsub():
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    r = aioredis.from_url(redis_url)
    pubsub = r.pubsub()
    await pubsub.subscribe("klarlens_ws_broadcast")
    print("FastAPI listening to Redis Pub/Sub channel 'klarlens_ws_broadcast'...")
    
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
                except Exception as e:
                    print(f"Error parsing Redis WS message: {e}")
            await asyncio.sleep(0.05)
    except asyncio.CancelledError:
        print("Redis Pub/Sub WS listener cancelled.")
    except Exception as e:
        print(f"Error in Redis pub/sub WS subscriber loop: {e}")
        await asyncio.sleep(5.0)
        asyncio.create_task(listen_to_redis_pubsub())


router = APIRouter(prefix="/ws", tags=["WebSockets"])

@router.websocket("/inbox")
async def websocket_inbox(websocket: WebSocket):
    """
    WebSocket endpoint for live inbox updates (new email notifications).
    """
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
    WebSocket endpoint for real-time streaming RAG chat sessions.
    Queries pool emails and streamsCited responses.
    """
    await websocket.accept()
    print("WS Client connected to Chat session.")
    try:
        while True:
            data = await websocket.receive_json()
            query_text = data.get("message", "")
            
            if not query_text.strip():
                continue
                
            # Perform Hybrid Search Retrieval over parsed opportunities
            async with AsyncSessionLocal() as session:
                sources = await hybrid_retrieve_emails(query_text, session, limit=3)
                
            if sources:
                context_blocks = []
                for idx, src in enumerate(sources):
                    context_blocks.append(
                        f"Source [{idx + 1}]:\n"
                        f"From: {src['sender']}\n"
                        f"Subject: {src['subject']}\n"
                        f"Content: {src['cleaned_body']}\n"
                    )
                context_str = "\n---\n".join(context_blocks)
                
                prompt = f"""
You are a helpful business intelligence assistant for klarlens.
Answer the user's question: "{query_text}" based STRICTLY on the email source contexts below.
Provide a clear, professional answer. 
You must cite the sources using the numeric tokens like [1], [2] when referencing information. 
Do not make up facts or include information that is not in the context.

### SOURCE CONTEXTS:
{context_str}
"""
            else:
                prompt = f"""
You are a helpful business intelligence assistant for klarlens.
The user is asking: "{query_text}".
Tell the user politely that no relevant email records were found in their processed opportunities to answer this question.
"""
            
            # Stream chat tokens
            async for token in llm_provider.chat_stream(prompt):
                await websocket.send_json({
                    "event": "token",
                    "text": token
                })
                
            # Stream citation metadata at completion of the response
            await websocket.send_json({
                "event": "done",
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
        print("WS Client disconnected from Chat session.")
    except Exception as e:
        print(f"Error in WebSocket Chat: {e}")

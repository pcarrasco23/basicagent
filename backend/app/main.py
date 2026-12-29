"""FastAPI app.

POST /jobs            start an agent run, returns { task_id }
WS   /ws/jobs/{id}    streams the run's events, ending with "result" or "error"
POST /documents       add a document to the knowledge base
"""
import json

import redis.asyncio as aioredis
from celery.result import AsyncResult
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from . import config, kb_client
from .events import stream_key
from .tasks import agent_job, celery_app

BLOCK_MS = 5000      # how long each Redis read waits for new events
MAX_IDLE_S = config.AGENT_TIMEOUT_S + 30  # give up if no events arrive for this long

app = FastAPI(title="Agent job server")
# The socket timeout must outlast BLOCK_MS: redis-py 8 defaults it to 5 s, which would
# cut off every blocking XREAD that finds no new events.
redis_client = aioredis.from_url(
    config.REDIS_URL, decode_responses=True, socket_timeout=BLOCK_MS / 1000 + 10
)


class ChatTurn(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    answer: str = Field(min_length=1, max_length=100_000)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    provider: config.Provider = "anthropic"
    history: list[ChatTurn] = Field(default=[], max_length=50)  # earlier in this chat, oldest first


class JobCreated(BaseModel):
    task_id: str


class DocumentIn(BaseModel):
    source: str = Field(min_length=1, max_length=200, description="A name, e.g. a filename")
    text: str = Field(min_length=1, max_length=500_000)


class DocumentAdded(BaseModel):
    source: str
    chunks: int


@app.post("/jobs", response_model=JobCreated, status_code=202)
def create_job(req: AskRequest) -> JobCreated:
    task = agent_job.delay(req.question, req.provider, [t.model_dump() for t in req.history])
    return JobCreated(task_id=task.id)


@app.post("/documents", response_model=DocumentAdded, status_code=201)
async def add_document(doc: DocumentIn) -> DocumentAdded:
    # The knowledge-base MCP server chunks, embeds and stores the document.
    try:
        async with kb_client.connect() as kb:
            result = await kb.call_tool("add_document", {"text": doc.text, "source": doc.source})
    except kb_client.KnowledgeBaseUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    if result.is_error:
        raise HTTPException(502, " ".join(getattr(b, "text", "") for b in result.content).strip())
    return DocumentAdded(**result.structured_content)


@app.websocket("/ws/jobs/{task_id}")
async def job_events(ws: WebSocket, task_id: str) -> None:
    await ws.accept()
    key = stream_key(task_id)
    last_id = "0"  # read from the beginning, so nothing is missed
    idle_s = 0.0

    try:
        await ws.send_json({"type": "status", "state": "QUEUED"})
        while True:
            resp = await redis_client.xread({key: last_id}, block=BLOCK_MS, count=100)
            if not resp:
                idle_s += BLOCK_MS / 1000
                # The worker may have died before it could report an error.
                state = AsyncResult(task_id, app=celery_app).state
                if state == "FAILURE" or idle_s >= MAX_IDLE_S:
                    await ws.send_json({"type": "error", "message": f"Job ended without a result ({state})"})
                    break
                continue

            idle_s = 0.0
            for _stream, entries in resp:
                for entry_id, fields in entries:
                    last_id = entry_id
                    event = json.loads(fields["data"])
                    await ws.send_json(event)
                    if event["type"] in ("result", "error"):
                        await ws.close()
                        return
        await ws.close()
    except (WebSocketDisconnect, RuntimeError):
        pass  # client went away

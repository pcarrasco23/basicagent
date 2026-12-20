# Knowledge-base agent: FastAPI + Celery + WebSockets + Claude + ChromaDB

```
Browser ──POST /jobs──▶ FastAPI ──queue──▶ Celery worker
   ▲                       │                   │  agent loop:
   │                       │                   │   Claude ⇄ search_knowledge_base (ChromaDB)
   └──WS /ws/jobs/{id}◀────┴── Redis Stream ◀──┘  events: step, tool_call, tool_result, result
```

1. `POST /jobs {question}` queues an agent run and returns `{ task_id }` (202).
2. The browser opens `ws://…/ws/jobs/{task_id}`.
3. The worker runs a tool-use loop: Claude decides what to search, the worker queries
   ChromaDB, sends the passages back, and repeats until Claude answers (max 6 turns, then a
   final answer is forced).
4. Every step is appended to a per-job **Redis Stream**. The WebSocket reads the stream from
   the beginning, so a late-connecting browser still sees every event, then closes after
   `result` or `error`.

## Run it

```bash
# 0. Config
cd backend && cp .env.example .env    # then put your ANTHROPIC_API_KEY in .env

# 1. Redis + Chroma server
docker compose up

# 2. Python deps (in backend/; needs uv: https://docs.astral.sh/uv/)
uv sync                     # creates .venv and installs exactly what's in uv.lock

# 3. Load the sample documents (first run downloads a ~80 MB embedding model)
uv run python -m app.ingest ../sample_docs

# 4. Celery worker
uv run celery -A app.tasks worker --loglevel=info    # Windows: add --pool=solo

# 5. API server (another terminal, in backend/)
uv run uvicorn app.main:app --reload --port 8000

# 6. Frontend
cd frontend && npm install && npm run dev            # open http://localhost:5173
```

Try: *"What's the refund policy for opened bags, and which roast is best for espresso?"*
You can add your own documents from the page, with `POST /documents`, or with `app.ingest`.

To replace the sample docs with the [MedQuAD](https://github.com/abachaa/MedQuAD) medical Q&A set
(cloned into `MedQuAD/`), run `uv run python -m app.ingest --reset ../MedQuAD` from `backend/`.
It takes about 10 minutes. The ADAM, Drugs and Herbs collections have no answers (removed for
copyright), so they're skipped.

## Files

| File | What it does |
|---|---|
| `backend/app/agent.py` | Claude tool-use loop and the `search_knowledge_base` tool. Run alone: `uv run python -m app.agent "question"` |
| `backend/app/vectorstore.py` | ChromaDB client, chunking, `add_document`, `search` |
| `backend/app/tasks.py` | Celery app and `agent_job` task |
| `backend/app/events.py` | Writes job events to a Redis Stream |
| `backend/app/main.py` | `POST /jobs`, `POST /documents`, `WS /ws/jobs/{id}` |
| `backend/app/ingest.py` | CLI to load `.md`/`.txt` files and MedQuAD `.xml` files; `--reset` empties the knowledge base first |
| `frontend/src/main.ts` | Ask form, live activity log, answer + sources, add-document form |

## WebSocket events

```ts
{ type: "status",      state: "QUEUED" | "STARTED" }
{ type: "step",        message: "Thinking…" }
{ type: "tool_call",   tool: "search_knowledge_base", input: { query, n_results } }
{ type: "tool_result", tool, count, sources: string[] }
{ type: "result",      data: { answer, sources, turns, stop_reason, usage, model } }
{ type: "error",       message }
```

## Notes

- **Embeddings:** Anthropic's API doesn't create embeddings, so Chroma's built-in local model
  (all-MiniLM-L6-v2) is used. For better retrieval, swap `get_embedding_function()` in
  `vectorstore.py` for Voyage AI (Anthropic's recommended embeddings provider) and re-ingest.
- **Chroma server vs. local folder:** with `CHROMA_HOST` set, the API and every worker process
  share the Chroma server safely. Leaving it empty stores data in `./chroma_data`, which is fine
  for quick experiments with a single worker.
- **Dependencies:** they're declared in `backend/pyproject.toml` and pinned in `uv.lock`.
  Add one with `uv add <package>` and commit both files. `uv run` keeps `.venv` in sync, so
  there's no need to activate it.
- **Model / limits:** `ANTHROPIC_MODEL`, `MAX_TOKENS`, `MAX_AGENT_TURNS` in `.env`.

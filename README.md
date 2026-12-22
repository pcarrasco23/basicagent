# Knowledge-base agent: FastAPI + Celery + WebSockets + Claude + MCP + ChromaDB

```
Browser ──POST /jobs──▶ FastAPI ──queue──▶ Celery worker ──MCP──▶ kb_server ──▶ ChromaDB
   ▲                       │                   │  agent loop:         search_knowledge_base
   │                       │                   │   Claude ⇄ tools     add_document
   └──WS /ws/jobs/{id}◀────┴── Redis Stream ◀──┘  events: step, tool_call, tool_result, result
```

1. `POST /jobs {question}` queues an agent run and returns `{ task_id }` (202).
2. The browser opens `ws://…/ws/jobs/{task_id}`.
3. The worker connects to the knowledge-base **MCP server** (`kb_server/`), gets its
   `search_knowledge_base` tool, and runs a tool-use loop: Claude decides what to search, the
   worker calls the tool over MCP, sends the passages back, and repeats until Claude answers
   (max 6 turns, then a final answer is forced).
4. Every step is appended to a per-job **Redis Stream**. The WebSocket reads the stream from
   the beginning, so a late-connecting browser still sees every event, then closes after
   `result` or `error`.

The MCP server is the only process that talks to ChromaDB. It owns chunking, embeddings and
search, so the API and workers don't load the embedding model.

## Run it

You need [uv](https://docs.astral.sh/uv/), Docker and Node. Each step after 1 runs in its own
terminal.

```bash
# 0. Config
cd backend && cp .env.example .env    # then put your ANTHROPIC_API_KEY in .env

# 1. Redis + Chroma server (repo root)
docker compose up

# 2. Load the sample documents (in kb_server/; first run downloads a ~80 MB embedding model)
uv run python -m kb_server.ingest ../sample_docs

# 3. Knowledge-base MCP server (in kb_server/) → http://127.0.0.1:8002/mcp
uv run python -m kb_server.server

# 4. Celery worker (in backend/)
uv run celery -A app.tasks worker --loglevel=info    # Windows: add --pool=solo

# 5. API server (in backend/)
uv run uvicorn app.main:app --reload --port 8000

# 6. Frontend (in frontend/)
npm install && npm run dev                           # open http://localhost:5173
```

`uv run` creates each project's `.venv` and installs what's in its `uv.lock` on first use.

Try: *"What's the refund policy for opened bags, and which roast is best for espresso?"*
You can add your own documents from the page, with `POST /documents`, or with
`kb_server.ingest`.

To replace the sample docs with the [MedQuAD](https://github.com/abachaa/MedQuAD) medical Q&A set
(cloned into `MedQuAD/`), run `uv run python -m kb_server.ingest --reset ../MedQuAD` from
`kb_server/`. It takes about 10 minutes. The ADAM, Drugs and Herbs collections have no answers
(removed for copyright), so they're skipped.

**After `--reset`, restart the MCP server.** Reset deletes the Chroma collection and creates a
new one, and a running server still holds the old one ("Collection … does not exist").

## Use the knowledge base from other MCP clients

Any MCP client can use the running server. For example, Claude Code:

```bash
claude mcp add --transport http knowledge-base http://127.0.0.1:8002/mcp
```

## Files

| File | What it does |
|---|---|
| `kb_server/kb_server/server.py` | MCP server: `search_knowledge_base` and `add_document` tools (Streamable HTTP) |
| `kb_server/kb_server/vectorstore.py` | ChromaDB client, chunking, `add_document`, `search` |
| `kb_server/kb_server/ingest.py` | CLI to load `.md`/`.txt` files and MedQuAD `.xml` files; `--reset` empties the knowledge base first |
| `backend/app/agent.py` | Claude tool-use loop; gets its tools from the MCP server. Run alone: `uv run python -m app.agent "question"` |
| `backend/app/kb_client.py` | Opens an MCP session to the knowledge-base server |
| `backend/app/tasks.py` | Celery app and `agent_job` task |
| `backend/app/events.py` | Writes job events to a Redis Stream |
| `backend/app/main.py` | `POST /jobs`, `POST /documents` (forwarded to the MCP server), `WS /ws/jobs/{id}` |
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

- **Which tools Claude gets:** the agent offers Claude only the tools named in `AGENT_TOOLS`
  in `agent.py` (`search_knowledge_base`). `add_document` is for the API and other clients.
- **Embeddings:** Anthropic's API doesn't create embeddings, so Chroma's built-in local model
  (all-MiniLM-L6-v2) is used. For better retrieval, swap `get_embedding_function()` in
  `kb_server/kb_server/vectorstore.py` for Voyage AI (Anthropic's recommended embeddings
  provider) and re-ingest.
- **Chroma server vs. local folder:** the MCP server uses the docker-compose Chroma server
  (`localhost:8001`) by default. Set `CHROMA_HOST=` (empty) in `kb_server/.env` to store data
  in `kb_server/chroma_data` instead. See `kb_server/.env.example`.
- **Dependencies:** `backend/` and `kb_server/` are separate uv projects, each with its own
  `pyproject.toml` and `uv.lock`. Add a dependency with `uv add <package>` in the right folder
  and commit both files. `uv run` keeps `.venv` in sync, so there's no need to activate it.
- **Model / limits:** `ANTHROPIC_MODEL`, `MAX_TOKENS`, `MAX_AGENT_TURNS` in `backend/.env`.

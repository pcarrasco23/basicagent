# Knowledge-base agent: FastAPI + Celery + WebSockets + Claude + MCP + ChromaDB

```
Browser ──POST /jobs──▶ FastAPI ──queue──▶ Celery worker ──MCP──▶ kb_server ──▶ ChromaDB
   ▲                       │                   │  agent loop:         search_knowledge_base
   │                       │                   │   Claude ⇄ tools     add_document
   └──WS /ws/jobs/{id}◀────┴── Redis Stream ◀──┘  events: step, tool_call, tool_result, result
```

1. `POST /jobs {question, provider, history}` (`provider`: `anthropic`, the default, or `vllm`;
   `history`: earlier `{question, answer}` pairs, for follow-ups) queues an agent run and returns `{ task_id }` (202).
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

## Run it (Docker)

You need Docker. Put your API key in `backend/.env` first:

```bash
cp backend/.env.example backend/.env    # then set ANTHROPIC_API_KEY
docker compose up --build               # open http://localhost:5173
```

That starts Redis, Chroma, the MCP server (`kb-server`), the Celery `worker`, the `api` and
the `frontend`. Add `--watch` (`docker compose up --build --watch`) to have code changes
applied as you save: Python services restart, the frontend hot-reloads, and a changed
`uv.lock` or `package-lock.json` rebuilds that image.

**Load documents** (the MCP server's container sees `sample_docs/` and `MedQuAD/` under `/data`;
the first run downloads a ~80 MB embedding model, kept in a volume):

```bash
docker compose exec kb-server python -m kb_server.ingest /data/sample_docs
docker compose exec kb-server python -m kb_server.ingest --reset /data/MedQuAD
```

The documents live in the `chroma-data` volume, so they survive restarts. `docker compose
down -v` deletes them.

Try: *"What's the refund policy for opened bags, and which roast is best for espresso?"*
You can also add documents from the page or with `POST /documents`.

[MedQuAD](https://github.com/abachaa/MedQuAD) is a medical Q&A set (clone it into `MedQuAD/`).
Loading it takes about 10 minutes. The ADAM, Drugs and Herbs collections have no answers
(removed for copyright), so they're skipped.

**After `--reset`, restart the MCP server** (`docker compose restart kb-server`). Reset
deletes the Chroma collection and creates a new one, and a running server still holds the old
one ("Collection … does not exist").

### Local model with vLLM (optional)

The `vllm` service runs Qwen3.5-9B (4-bit) on an NVIDIA GPU with 16 GB. Pick
it per question with the **Answer with** dropdown. It's in a Compose profile, so a plain `docker compose up` doesn't start it:

```bash
docker compose --profile vllm up -d vllm    # first run downloads a ~10 GB image and a ~9 GB model
docker compose logs -f vllm                 # wait for "Application startup complete"
docker compose stop vllm                    # frees the GPU
```

It listens on `localhost:8003` (`http://vllm:8000` from other containers) under the model name
`qwen3.5-9b`, and speaks both the OpenAI and the Anthropic Messages API.

### Without Docker for the app

Run only Redis and Chroma in Docker (`docker compose up redis chroma`), then each of these in
its own terminal ([uv](https://docs.astral.sh/uv/) installs each project's dependencies on
first use):

```bash
cd kb_server && uv run python -m kb_server.server                   # MCP server, :8002
cd backend && uv run celery -A app.tasks worker --loglevel=info --pool threads --concurrency 20
cd backend && uv run uvicorn app.main:app --reload --port 8000      # API
cd frontend && npm install && npm run dev                           # http://localhost:5173
```

Load documents from `kb_server/` with `uv run python -m kb_server.ingest ../sample_docs`.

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
| `backend/app/agent.py` | Claude tool-use loop; gets its tools from the MCP server. Run alone: `uv run python -m app.agent [--provider vllm] "question"` |
| `backend/app/kb_client.py` | Opens an MCP session to the knowledge-base server |
| `backend/app/tasks.py` | Celery app and `agent_job` task |
| `backend/app/events.py` | Writes job events to a Redis Stream |
| `backend/app/main.py` | `POST /jobs`, `POST /documents` (forwarded to the MCP server), `WS /ws/jobs/{id}` |
| `frontend/src/main.ts` | Chat page: transcript (progress bullets, answers, sources), input box, add-document dialog |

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

- **Qwen must search first:** `agent.py` forces a search on Qwen's first step, because it often
  answered follow-ups from memory. Even "thanks" triggers a search. Claude decides for itself.
- **Chat memory:** the browser keeps the conversation and sends it with each question, so
  reloading the page or **New chat** clears it. Only questions and answers are sent, not old
  search results, and the oldest are dropped past `HISTORY_MAX_CHARS`.
- **Which tools Claude gets:** the agent offers Claude only the tools named in `AGENT_TOOLS`
  in `agent.py` (`search_knowledge_base`). `add_document` is for the API and other clients.
- **Embeddings:** Anthropic's API doesn't create embeddings, so Chroma's built-in local model
  (all-MiniLM-L6-v2) is used. For better retrieval, swap `get_embedding_function()` in
  `kb_server/kb_server/vectorstore.py` for Voyage AI (Anthropic's recommended embeddings
  provider) and re-ingest.
- **Chroma server vs. local folder:** the MCP server uses the docker-compose Chroma server
  (`localhost:8001`) by default. Set `CHROMA_HOST=` (empty) in `kb_server/.env` to store data
  in `kb_server/chroma_data` instead (when running without Docker). See `kb_server/.env.example`.
- **Dependencies:** `backend/` and `kb_server/` are separate uv projects, each with its own
  `pyproject.toml` and `uv.lock`. Add a dependency with `uv add <package>` in the right folder
  and commit both files. `uv run` keeps `.venv` in sync, so there's no need to activate it.
- **Model / limits:** `ANTHROPIC_MODEL`, `VLLM_MODEL`, `VLLM_BASE_URL`, `MAX_TOKENS`, `MAX_AGENT_TURNS` in `backend/.env`.

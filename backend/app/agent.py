"""A tool-using Claude agent that answers questions from the vector DB."""
import json
from typing import Any, Callable

import anthropic

from . import config, vectorstore

Emit = Callable[[dict], None]

SYSTEM_PROMPT = """You are a helpful research assistant with access to a knowledge base.
Use the search_knowledge_base tool to find relevant information before answering.
You may search several times with different queries if the first results are not enough.
Base your answer on what you find, and cite sources in square brackets, e.g. [handbook.md].
If the knowledge base does not contain the answer, say so plainly instead of guessing."""

TOOLS = [
    {
        "name": "search_knowledge_base",
        "description": (
            "Semantic search over the user's knowledge base. Returns the most relevant "
            "text passages with their source names. Use short, specific queries."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "What to search for."},
                "n_results": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 10,
                    "description": "How many passages to return (default 5).",
                },
            },
            "required": ["query"],
        },
    }
]


def _run_tool(name: str, args: dict, sources: dict[str, dict], emit: Emit) -> str:
    if name != "search_knowledge_base":
        raise ValueError(f"Unknown tool: {name}")

    hits = vectorstore.search(args["query"], int(args.get("n_results", 5)))
    for h in hits:
        sources.setdefault(h["source"], {"source": h["source"], "snippet": h["text"][:200]})
    emit({"type": "tool_result", "tool": name, "count": len(hits),
          "sources": sorted({h["source"] for h in hits})})

    if not hits:
        return "No results: the knowledge base is empty or nothing matched."
    return "\n\n".join(f"[{h['source']}] (chunk {h['chunk']})\n{h['text']}" for h in hits)


def run_agent(question: str, emit: Emit, client: anthropic.Anthropic | None = None) -> dict[str, Any]:
    """Run the agent loop until Claude answers without calling a tool."""
    client = client or anthropic.Anthropic()
    messages: list[dict] = [{"role": "user", "content": question}]
    sources: dict[str, dict] = {}
    usage = {"input_tokens": 0, "output_tokens": 0}

    for turn in range(config.MAX_AGENT_TURNS + 1):
        last_turn = turn == config.MAX_AGENT_TURNS
        emit({"type": "step", "message": "Thinking…" if turn == 0 else "Reviewing results…"})

        response = client.messages.create(
            model=config.ANTHROPIC_MODEL,
            max_tokens=config.MAX_TOKENS,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            # On the last turn, force a final answer instead of more searching.
            tool_choice={"type": "none"} if last_turn else {"type": "auto"},
            messages=messages,
        )
        usage["input_tokens"] += response.usage.input_tokens
        usage["output_tokens"] += response.usage.output_tokens

        if response.stop_reason != "tool_use":
            answer = "".join(b.text for b in response.content if b.type == "text").strip()
            return {
                "answer": answer,
                "sources": list(sources.values()),
                "turns": turn + 1,
                "stop_reason": response.stop_reason,
                "usage": usage,
                "model": config.ANTHROPIC_MODEL,
            }

        # Claude asked for tools: run each one and send the results back.
        messages.append({"role": "assistant", "content": response.content})
        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            emit({"type": "tool_call", "tool": block.name, "input": block.input})
            try:
                content, is_error = _run_tool(block.name, block.input, sources, emit), False
            except Exception as exc:  # report tool errors to Claude rather than crashing
                content, is_error = f"Tool error: {exc}", True
            tool_results.append(
                {"type": "tool_result", "tool_use_id": block.id, "content": content, "is_error": is_error}
            )
        messages.append({"role": "user", "content": tool_results})

    raise RuntimeError("Agent stopped without an answer")  # unreachable in practice


if __name__ == "__main__":  # quick CLI test: python -m app.agent "your question"
    import sys

    print(json.dumps(run_agent(" ".join(sys.argv[1:]), emit=print), indent=2))

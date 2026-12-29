"""A tool-using Claude agent that answers questions from the knowledge base.

The knowledge base lives in a separate MCP server (kb_server/). This module
connects to it, offers its search tool to Claude, and runs the tool-use loop.
"""
import asyncio
import json
from typing import Any, Callable

import anthropic
from mcp import Client

from . import config, kb_client

Emit = Callable[[dict], None]

SYSTEM_PROMPT = """You are a helpful research assistant with access to a knowledge base.
Use the search_knowledge_base tool to find relevant information before answering.
You may search several times with different queries if the first results are not enough.
Base your answer on what you find, and cite sources in square brackets, e.g. [handbook.md].
If the knowledge base does not contain the answer, say so plainly instead of guessing."""

# The MCP server also offers add_document; Claude only gets to search.
AGENT_TOOLS = {"search_knowledge_base"}


async def _load_tools(kb: Client) -> list[dict]:
    """The server's tool definitions, in the shape the Messages API expects."""
    listed = await kb.list_tools()
    return [
        {"name": t.name, "description": t.description or "", "input_schema": t.input_schema}
        for t in listed.tools
        if t.name in AGENT_TOOLS
    ]


async def _run_tool(kb: Client, name: str, args: dict, sources: dict[str, dict], emit: Emit) -> str:
    if name not in AGENT_TOOLS:
        raise ValueError(f"Unknown tool: {name}")

    result = await kb.call_tool(name, args)
    if result.is_error:
        raise RuntimeError(" ".join(getattr(b, "text", "") for b in result.content).strip())

    hits = result.structured_content["passages"]
    for h in hits:
        sources.setdefault(h["source"], {"source": h["source"], "snippet": h["text"][:200]})
    emit({"type": "tool_result", "tool": name, "count": len(hits),
          "sources": sorted({h["source"] for h in hits})})

    if not hits:
        return "No results: the knowledge base is empty or nothing matched."
    return "\n\n".join(f"[{h['source']}] (chunk {h['chunk']})\n{h['text']}" for h in hits)


async def _run_tool_call(kb: Client, block: Any, sources: dict[str, dict], emit: Emit) -> dict:
    """Run one tool_use block and return its tool_result for Claude."""
    emit({"type": "tool_call", "tool": block.name, "input": block.input})
    try:
        content = await _run_tool(kb, block.name, block.input, sources, emit)
        is_error = False
    except Exception as exc:  # report tool errors to Claude rather than crashing
        content, is_error = f"Tool error: {exc}", True
    return {"type": "tool_result", "tool_use_id": block.id, "content": content, "is_error": is_error}


async def run_agent_async(
    question: str, emit: Emit, client: anthropic.AsyncAnthropic | None = None
) -> dict[str, Any]:
    """Run the agent, giving up after AGENT_TIMEOUT_S."""
    try:
        async with asyncio.timeout(config.AGENT_TIMEOUT_S):
            return await _agent_loop(question, emit, client)
    except TimeoutError:
        raise TimeoutError(f"The agent run took longer than {config.AGENT_TIMEOUT_S} s") from None


async def _agent_loop(
    question: str, emit: Emit, client: anthropic.AsyncAnthropic | None
) -> dict[str, Any]:
    """Run the agent loop until Claude answers without calling a tool."""
    client = client or anthropic.AsyncAnthropic()
    messages: list[dict] = [{"role": "user", "content": question}]
    sources: dict[str, dict] = {}
    usage = {"input_tokens": 0, "output_tokens": 0}

    async with kb_client.connect() as kb:
        tools = await _load_tools(kb)

        for turn in range(config.MAX_AGENT_TURNS + 1):
            last_turn = turn == config.MAX_AGENT_TURNS
            emit({"type": "step", "message": "Thinking…" if turn == 0 else "Reviewing results…"})

            response = await client.messages.create(
                model=config.ANTHROPIC_MODEL,
                max_tokens=config.MAX_TOKENS,
                system=SYSTEM_PROMPT,
                tools=tools,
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

            # Claude asked for tools: run them on the MCP server at the same time (one MCP
            # session handles concurrent calls) and send the results back, in order.
            messages.append({"role": "assistant", "content": response.content})
            calls = [b for b in response.content if b.type == "tool_use"]
            tool_results = await asyncio.gather(*(_run_tool_call(kb, b, sources, emit) for b in calls))
            messages.append({"role": "user", "content": list(tool_results)})

    raise RuntimeError("Agent stopped without an answer")  # unreachable in practice


def run_agent(question: str, emit: Emit) -> dict[str, Any]:
    """Synchronous entry point, for the Celery task and the CLI."""
    return asyncio.run(run_agent_async(question, emit))


if __name__ == "__main__":  # quick CLI test: python -m app.agent "your question"
    import sys

    print(json.dumps(run_agent(" ".join(sys.argv[1:]), emit=print), indent=2))

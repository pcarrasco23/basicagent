"""A tool-using agent that answers questions from the knowledge base.

The model is Claude or a local one on vLLM, chosen per question (see _connect_model).

The knowledge base lives in a separate MCP server (kb_server/). This module
connects to it, offers its search tool to the model, and runs the tool-use loop.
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
Search for every new question, including follow-ups: turn a follow-up like "how is it treated?"
into a full search query. Your earlier answers are not a source, and neither is your own knowledge.
You may search several times with different queries if the first results are not enough.
Base your answer on what you find, and cite sources in square brackets, e.g. [handbook.md].
If the knowledge base does not contain the answer, say so plainly instead of guessing."""

FINAL_TURN_PROMPT = """You have no searches left. Answer the question now from the results above,
and say what is missing if they don't cover everything."""

# The MCP server also offers add_document; the model only gets to search.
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
    """Run one tool_use block and return its tool_result for the model."""
    emit({"type": "tool_call", "tool": block.name, "input": block.input})
    try:
        content = await _run_tool(kb, block.name, block.input, sources, emit)
        is_error = False
    except Exception as exc:  # report tool errors to the model rather than crashing
        content, is_error = f"Tool error: {exc}", True
    return {"type": "tool_result", "tool_use_id": block.id, "content": content, "is_error": is_error}


def _connect_model(provider: config.Provider) -> tuple[anthropic.AsyncAnthropic, str]:
    """The API client and model name for a provider. vLLM speaks Anthropic's Messages API."""
    if provider == "vllm":
        # vLLM needs no key, but the SDK does. Never send it the real one.
        client = anthropic.AsyncAnthropic(base_url=config.VLLM_BASE_URL, api_key="not-needed")
        return client, config.VLLM_MODEL
    return anthropic.AsyncAnthropic(), config.ANTHROPIC_MODEL


async def run_agent_async(
    question: str,
    emit: Emit,
    provider: config.Provider = "anthropic",
    history: list[dict] | None = None,
) -> dict[str, Any]:
    """Run the agent, giving up after AGENT_TIMEOUT_S."""
    try:
        async with asyncio.timeout(config.AGENT_TIMEOUT_S):
            return await _agent_loop(question, emit, provider, history or [])
    except TimeoutError:
        raise TimeoutError(f"The agent run took longer than {config.AGENT_TIMEOUT_S} s") from None
    except Exception as exc:
        # The MCP session's task group wraps errors in ExceptionGroups: dig out the real one.
        cause = exc
        while isinstance(cause, ExceptionGroup) and len(cause.exceptions) == 1:
            cause = cause.exceptions[0]
        if provider == "vllm" and isinstance(cause, anthropic.APIConnectionError):
            raise RuntimeError(
                f"The local model at {config.VLLM_BASE_URL} isn't ready. If you just started it, "
                "it's still loading: wait until `docker compose ps vllm` says healthy. "
                "If it isn't running: `docker compose --profile vllm up -d vllm`."
            ) from cause
        raise cause


def _past_messages(history: list[dict]) -> list[dict]:
    """Earlier questions and answers as messages: the newest that fit in HISTORY_MAX_CHARS."""
    messages: list[dict] = []
    room = config.HISTORY_MAX_CHARS
    for past in reversed(history):
        room -= len(past["question"]) + len(past["answer"])
        if room < 0:
            break
        messages[:0] = [
            {"role": "user", "content": past["question"]},
            {"role": "assistant", "content": past["answer"]},
        ]
    return messages


async def _agent_loop(
    question: str, emit: Emit, provider: config.Provider, history: list[dict]
) -> dict[str, Any]:
    """Run the agent loop until the model answers without calling a tool."""
    client, model = _connect_model(provider)
    messages = [*_past_messages(history), {"role": "user", "content": question}]
    sources: dict[str, dict] = {}
    usage = {"input_tokens": 0, "output_tokens": 0}

    async with kb_client.connect() as kb:
        tools = await _load_tools(kb)

        for turn in range(config.MAX_AGENT_TURNS + 1):
            last_turn = turn == config.MAX_AGENT_TURNS
            emit({"type": "step", "message": "Thinking…" if turn == 0 else "Reviewing results…"})

            if last_turn:  # force a final answer instead of more searching
                tool_choice = {"type": "none"}
            elif turn == 0 and provider == "vllm":
                # Left to choose, Qwen often answers follow-ups from memory, with made-up citations.
                tool_choice = {"type": "any"}
            else:
                tool_choice = {"type": "auto"}

            response = await client.messages.create(
                model=model,
                max_tokens=config.MAX_TOKENS,
                system=SYSTEM_PROMPT,
                tools=tools,
                tool_choice=tool_choice,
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
                    "model": model,
                }

            # The model asked for tools: run them on the MCP server at the same time (one MCP
            # session handles concurrent calls) and send the results back, in order.
            messages.append({"role": "assistant", "content": response.content})
            calls = [b for b in response.content if b.type == "tool_use"]
            tool_results = await asyncio.gather(*(_run_tool_call(kb, b, sources, emit) for b in calls))
            content = list(tool_results)
            if turn + 1 == config.MAX_AGENT_TURNS:
                # tool_choice "none" isn't enough for Qwen: it tries to search anyway, vLLM drops
                # the call, and the answer comes back empty. So say it in words too.
                content.append({"type": "text", "text": FINAL_TURN_PROMPT})
            messages.append({"role": "user", "content": content})

    raise RuntimeError("Agent stopped without an answer")  # unreachable in practice


def run_agent(
    question: str,
    emit: Emit,
    provider: config.Provider = "anthropic",
    history: list[dict] | None = None,
) -> dict[str, Any]:
    """Synchronous entry point, for the Celery task and the CLI."""
    return asyncio.run(run_agent_async(question, emit, provider, history))


if __name__ == "__main__":  # quick CLI test: python -m app.agent [--provider vllm] "your question"
    import argparse
    from typing import get_args

    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("--provider", choices=get_args(config.Provider), default="anthropic")
    args = parser.parse_args()
    print(json.dumps(run_agent(args.question, print, args.provider), indent=2))

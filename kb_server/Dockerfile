FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"
WORKDIR /app

# Dependencies first, so code changes don't reinstall them
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-install-project

COPY kb_server ./kb_server

# Run as a non-root user; the embedding model (~80 MB) is cached in a volume at ~/.cache/chroma
RUN useradd --create-home app && mkdir -p /home/app/.cache/chroma && chown -R app /home/app/.cache
USER app

EXPOSE 8002
CMD ["python", "-m", "kb_server.server"]

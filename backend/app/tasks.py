"""Celery app and the agent background task."""
from celery import Celery

from . import config
from .agent import run_agent
from .events import publish

celery_app = Celery("worker", broker=config.REDIS_URL, backend=config.REDIS_URL)
celery_app.conf.update(
    task_track_started=True,
    result_expires=3600,
    # Agent jobs are long and mostly wait on the model: take one job at a time per worker
    # thread, so a queued job never waits behind a busy thread while another is idle.
    # (The run's time limit is enforced in agent.py: the thread pool ignores Celery's.)
    worker_prefetch_multiplier=1,
)


@celery_app.task(bind=True)
def agent_job(
    self,
    question: str,
    provider: config.Provider = "anthropic",
    history: list[dict] | None = None,
) -> dict:
    task_id = self.request.id

    def emit(event: dict) -> None:
        publish(task_id, event)

    emit({"type": "status", "state": "STARTED"})
    try:
        result = run_agent(question, emit, provider, history)
    except Exception as exc:
        emit({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
        raise
    emit({"type": "result", "data": result})
    return result

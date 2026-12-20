"""Celery app and the agent background task."""
from celery import Celery

from . import config
from .agent import run_agent
from .events import publish

celery_app = Celery("worker", broker=config.REDIS_URL, backend=config.REDIS_URL)
celery_app.conf.update(
    task_track_started=True,
    result_expires=3600,
    task_soft_time_limit=300,  # an agent run should never take more than 5 minutes
    task_time_limit=330,
)


@celery_app.task(bind=True)
def agent_job(self, question: str) -> dict:
    task_id = self.request.id

    def emit(event: dict) -> None:
        publish(task_id, event)

    emit({"type": "status", "state": "STARTED"})
    try:
        result = run_agent(question, emit)
    except Exception as exc:
        emit({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
        raise
    emit({"type": "result", "data": result})
    return result

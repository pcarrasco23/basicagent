"""Per-job event log in a Redis Stream.

The worker appends events; the WebSocket reads them from the start, so a
browser that connects late still receives every event (no race conditions).
"""
import json

import redis

from . import config

_redis = redis.Redis.from_url(config.REDIS_URL, decode_responses=True)


def stream_key(task_id: str) -> str:
    return f"job:{task_id}:events"


def publish(task_id: str, event: dict) -> None:
    key = stream_key(task_id)
    _redis.xadd(key, {"data": json.dumps(event)}, maxlen=1000, approximate=True)
    _redis.expire(key, config.EVENT_TTL_S)

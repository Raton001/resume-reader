"""Fixed-window rate limiter backed by Redis, with an in-memory fallback (tests / Redis outage)."""

import logging
import threading
import time

import redis

from app.core.config import settings

log = logging.getLogger(__name__)


class RateLimiter:
    def __init__(self) -> None:
        self._redis: redis.Redis | None = None
        self._memory: dict[str, tuple[int, float]] = {}
        self._lock = threading.Lock()
        self._redis_failed_at = 0.0

    def _client(self) -> redis.Redis | None:
        if settings.CELERY_TASK_ALWAYS_EAGER or settings.ENVIRONMENT == "test":
            return None
        if self._redis_failed_at and time.time() - self._redis_failed_at < 30:
            return None
        if self._redis is None:
            self._redis = redis.Redis.from_url(settings.REDIS_URL, socket_timeout=1, socket_connect_timeout=1)
        return self._redis

    def hit(self, key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int]:
        """Register a hit. Returns (allowed, retry_after_seconds)."""
        if not settings.RATE_LIMIT_ENABLED:
            return True, 0
        bucket = int(time.time() // window_seconds)
        full_key = f"rl:{key}:{bucket}"
        retry_after = window_seconds - int(time.time() % window_seconds)
        client = self._client()
        if client is not None:
            try:
                pipe = client.pipeline()
                pipe.incr(full_key)
                pipe.expire(full_key, window_seconds + 5)
                count = pipe.execute()[0]
                return count <= limit, retry_after
            except redis.RedisError as exc:  # degrade gracefully to in-memory
                log.warning("Rate limiter Redis unavailable, using in-memory fallback: %s", exc)
                self._redis_failed_at = time.time()
        with self._lock:
            now = time.time()
            count, expires = self._memory.get(full_key, (0, now + window_seconds))
            if expires < now:
                count = 0
            count += 1
            self._memory[full_key] = (count, now + window_seconds)
            if len(self._memory) > 10_000:
                self._memory = {k: v for k, v in self._memory.items() if v[1] > now}
            return count <= limit, retry_after

    def reset(self) -> None:
        with self._lock:
            self._memory.clear()


limiter = RateLimiter()

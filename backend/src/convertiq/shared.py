"""State that must be shared when more than one API replica runs: rate limits and the live steps of a running audit.

With CONVERTIQ_REDIS_URL set, both live in Redis so every replica sees the same counts and any replica can show a trace that
another replica is producing. Without it they stay in memory (one process). If Redis goes down the API keeps serving: limits
fall back to per-process counting and traces to memory, and /ready reports the degraded state instead of failing requests.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from collections import defaultdict, deque
from typing import Any

log = logging.getLogger("convertiq.shared")
TRACE_TTL = 3600           # a trace of an audit that died is forgotten after an hour


class _MemoryLimiter:
    def __init__(self):
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, key: str, limit: int, window: float) -> bool:
        t = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and q[0] < t - window:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(t)
            if len(self.hits) > 20000:
                self.hits.clear()
            return True


class Shared:
    def __init__(self, client: Any | None = None):
        self.r = client
        self._mem = _MemoryLimiter()
        self._traces: dict[str, list[dict[str, Any]]] = {}
        self.degraded = False

    @classmethod
    def from_url(cls, url: str) -> "Shared":
        if not url:
            return cls(None)
        import redis
        return cls(redis.Redis.from_url(url, decode_responses=True, socket_timeout=1.5, socket_connect_timeout=1.5))

    @property
    def backend(self) -> str:
        return "redis" if self.r is not None else "memory"

    def _down(self, e: Exception) -> None:
        if not self.degraded:
            log.warning("Redis unavailable, using per-process state: %s", e)
        self.degraded = True

    # ---- rate limits (fixed window; a burst at a window edge can reach about twice the limit, which is fine for abuse control) ----
    def allow(self, key: str, limit: int, window: float) -> bool:
        if self.r is not None:
            try:
                k = "rl:" + key
                n = self.r.incr(k)
                if n == 1:
                    self.r.expire(k, int(window) + 1)
                self.degraded = False
                return n <= limit
            except Exception as e:                  # a broken limiter must never take the API down
                self._down(e)
        return self._mem.allow(key, limit, window)

    # ---- live traces ----
    def trace_start(self, audit_id: str) -> None:
        self._traces[audit_id] = []
        if self.r is not None:
            try:
                self.r.delete("trace:" + audit_id)
            except Exception as e:
                self._down(e)

    def trace_add(self, audit_id: str, step: dict[str, Any]) -> None:
        if audit_id in self._traces:
            self._traces[audit_id].append(step)
        if self.r is not None:
            try:
                k = "trace:" + audit_id
                self.r.rpush(k, json.dumps(step))
                self.r.expire(k, TRACE_TTL)
            except Exception as e:
                self._down(e)

    def trace_get(self, audit_id: str) -> list[dict[str, Any]] | None:
        """Steps of a running audit, or None when none is running (then the saved trace in the audit result is used)."""
        if audit_id in self._traces:
            return list(self._traces[audit_id])
        if self.r is not None:
            try:
                raw = self.r.lrange("trace:" + audit_id, 0, -1)
                return [json.loads(x) for x in raw] if raw else None
            except Exception as e:
                self._down(e)
        return None

    def trace_end(self, audit_id: str) -> None:
        self._traces.pop(audit_id, None)
        if self.r is not None:
            try:
                self.r.delete("trace:" + audit_id)
            except Exception as e:
                self._down(e)

    # ---- health ----
    def ping(self) -> bool:
        if self.r is None:
            return True
        try:
            self.r.ping()
            self.degraded = False
            return True
        except Exception as e:
            self._down(e)
            return False

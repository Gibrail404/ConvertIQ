"""Durable job queue in the database (see docs/adr/0001-queue-graph-crawl.md).

At-least-once delivery: a job is a row; a worker claims it with a lock and a lease; if the worker dies, the lease runs out and
another worker takes the job. So every handler must be safe to run twice. Retries back off exponentially with jitter, and a job
that keeps failing becomes `dead` with its last error kept.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import random
import threading
import time
import uuid
from typing import Any, Callable

from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError

from .db import Job, new_id, now

log = logging.getLogger("convertiq.queue")
LEASE_SECONDS = 300          # a running job that has not been heard from for this long is considered abandoned
Handler = Callable[[dict[str, Any], "Context"], None]


def enqueue(s, kind: str, payload: dict[str, Any], key: str, max_attempts: int = 3, run_after: dt.datetime | None = None) -> tuple[Job, bool]:
    """Queue a job once. The same key never produces a second job: returns (job, created)."""
    existing = s.scalar(select(Job).where(Job.key == key))
    if existing:
        return existing, False
    job = Job(id=new_id("job"), key=key, kind=kind, payload=payload, max_attempts=max_attempts, run_after=run_after or now())
    s.add(job)
    try:
        s.commit()
    except IntegrityError:               # two requests raced on the same key: the other one won
        s.rollback()
        return s.scalar(select(Job).where(Job.key == key)), False
    return job, True


def claim(s, worker_id: str, lease: int = LEASE_SECONDS) -> Job | None:
    """Take the oldest job that is due, or whose worker vanished. Rows are locked with SKIP LOCKED on Postgres so workers never fight."""
    t = now()
    stale = t - dt.timedelta(seconds=lease)
    q = (select(Job).where(or_(and_(Job.status == "queued", Job.run_after <= t), and_(Job.status == "running", Job.locked_at < stale)))
         .order_by(Job.run_after).limit(1).with_for_update(skip_locked=True))
    job = s.scalar(q)
    if job is None:
        s.rollback()
        return None
    if job.status == "running" and job.attempts >= job.max_attempts:        # abandoned too many times: stop retrying
        job.status, job.last_error, job.finished = "dead", "Worker stopped answering on every attempt.", t
        s.commit()
        return None
    # Compare-and-set: only one worker's UPDATE can match the row as we read it, so even without row locks (SQLite) a job is never taken twice.
    won = s.execute(update(Job).where(Job.id == job.id, Job.status == job.status, Job.attempts == job.attempts, Job.locked_at.is_(None) if job.locked_at is None else Job.locked_at == job.locked_at)
                    .values(status="running", locked_by=worker_id, locked_at=t, attempts=job.attempts + 1)).rowcount
    s.commit()
    if won != 1:
        return None
    s.refresh(job)
    return job


def heartbeat(s, job_id: str) -> None:
    job = s.get(Job, job_id)
    if job and job.status == "running":
        job.locked_at = now()
        s.commit()


def complete(s, job_id: str) -> None:
    job = s.get(Job, job_id)
    job.status, job.finished, job.locked_by = "done", now(), None
    s.commit()


def fail(s, job_id: str, error: str) -> str:
    """Retry later with exponential backoff and jitter, or mark dead once attempts are used up. Returns the new status."""
    job = s.get(Job, job_id)
    job.last_error = error[:2000]
    job.locked_by = None
    if job.attempts >= job.max_attempts:
        job.status, job.finished = "dead", now()
    else:
        delay = min(300, 5 * 2 ** (job.attempts - 1)) * random.uniform(0.8, 1.2)
        job.status, job.run_after = "queued", now() + dt.timedelta(seconds=delay)
    s.commit()
    return job.status


class Context:
    """What a handler gets besides its payload: a way to open a database session and a way to say 'still alive'."""

    def __init__(self, sm, job_id: str, attempt: int = 1, max_attempts: int = 1):
        self.sm, self.job_id, self.attempt, self.max_attempts = sm, job_id, attempt, max_attempts

    def beat(self) -> None:
        with self.sm() as s:
            heartbeat(s, self.job_id)


class Worker:
    def __init__(self, sm, handlers: dict[str, Handler], worker_id: str | None = None):
        self.sm, self.handlers = sm, handlers
        self.id = worker_id or f"w-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self.wake = threading.Event()
        self.tickers: list[Callable[[], Any]] = []         # small periodic jobs (the scheduler); their state lives in the database
        self._last_tick = 0.0

    def tick(self, every: float = 30.0) -> None:
        if time.monotonic() - self._last_tick < every:
            return
        self._last_tick = time.monotonic()
        for t in self.tickers:
            try:
                t()
            except Exception:
                log.exception("ticker failed")

    def run_once(self) -> bool:
        """Run one due job. Returns False when there was nothing to do."""
        with self.sm() as s:
            job = claim(s, self.id)
            if job is None:
                return False
            kind, payload, job_id, attempt, max_attempts = job.kind, dict(job.payload), job.id, job.attempts, job.max_attempts
        handler = self.handlers.get(kind)
        try:
            if handler is None:
                raise RuntimeError(f"no handler for job kind {kind!r}")
            handler(payload, Context(self.sm, job_id, attempt, max_attempts))
        except Exception as e:      # a failing job must never take the worker down
            log.exception("job %s (%s) failed", job_id, kind)
            with self.sm() as s:
                fail(s, job_id, f"{type(e).__name__}: {e}")
        else:
            with self.sm() as s:
                complete(s, job_id)
        return True

    def drain(self, limit: int = 100) -> int:
        n = 0
        while n < limit and self.run_once():
            n += 1
        return n

    def loop(self, stop: threading.Event, idle: float = 2.0) -> None:
        while not stop.is_set():
            try:
                self.tick()
                if not self.run_once():
                    self.wake.wait(idle)
                    self.wake.clear()
            except Exception:            # the database itself was unreachable: wait and try again
                log.exception("worker loop error")
                stop.wait(idle)


def start_embedded(worker: Worker) -> threading.Event:
    stop = threading.Event()
    threading.Thread(target=worker.loop, args=(stop,), daemon=True, name="convertiq-worker").start()
    return stop

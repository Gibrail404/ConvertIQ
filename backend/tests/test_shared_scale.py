"""Phase 1 scale and fault behaviour: shared rate limits and traces across replicas, Redis failure, and workers that never double-run a job."""
import os
import tempfile
import threading
import time

import fakeredis
import pytest
from sqlalchemy import select

from convertiq import queue as q
from convertiq.db import Job, make_engine, make_sessionmaker
from convertiq.shared import Shared


def two_replicas():
    server = fakeredis.FakeServer()
    return Shared(fakeredis.FakeRedis(server=server, decode_responses=True)), Shared(fakeredis.FakeRedis(server=server, decode_responses=True))


def test_rate_limit_is_shared_between_replicas():
    a, b = two_replicas()
    got = [a.allow("login:1.2.3.4", 5, 60) for _ in range(3)] + [b.allow("login:1.2.3.4", 5, 60) for _ in range(3)]
    assert got == [True, True, True, True, True, False]            # six requests split over two replicas still hit one limit of five
    assert b.allow("login:9.9.9.9", 5, 60) is True                   # another caller is unaffected


def test_trace_written_by_one_replica_is_readable_from_another():
    a, b = two_replicas()
    a.trace_start("au1")
    a.trace_add("au1", {"i": 1, "kind": "open", "text": "opened"})
    a.trace_add("au1", {"i": 2, "kind": "page", "text": "read"})
    assert [s["i"] for s in b.trace_get("au1")] == [1, 2]
    a.trace_end("au1")
    assert b.trace_get("au1") is None


class DeadRedis:
    def __getattr__(self, name):
        def boom(*a, **k):
            raise ConnectionError("redis is down")
        return boom


def test_redis_outage_degrades_instead_of_failing():
    s = Shared(DeadRedis())
    assert [s.allow("k", 2, 60) for _ in range(3)] == [True, True, False]      # falls back to counting in this process
    s.trace_start("x"); s.trace_add("x", {"i": 1})
    assert s.trace_get("x") == [{"i": 1}]
    assert s.ping() is False and s.degraded is True


def test_two_api_replicas_share_limits_and_database():
    from fastapi.testclient import TestClient
    from convertiq import api
    path = os.path.join(tempfile.mkdtemp(), "shared.db")
    old = os.environ["DATABASE_URL"]
    os.environ["DATABASE_URL"] = f"sqlite:///{path}"
    try:
        sa, sb = two_replicas()
        app1, app2 = api.create_app(shared=sa), api.create_app(shared=sb)
    finally:
        os.environ["DATABASE_URL"] = old
    c1, c2 = TestClient(app1), TestClient(app2)
    tok = c1.post("/v1/auth/signup", json={"email": "r@example.com", "password": "password123", "name": "R"}).json()["token"]
    assert c2.get("/v1/stores", headers={"Authorization": "Bearer " + tok}).status_code == 200      # a session made on replica 1 works on replica 2
    body = {"email": "r@example.com", "password": "wrong-password"}
    codes = [c1.post("/v1/auth/login", json=body).status_code for _ in range(10)] + [c2.post("/v1/auth/login", json=body).status_code for _ in range(10)]
    assert 429 not in codes
    assert c2.post("/v1/auth/login", json=body).status_code == 429 or c1.post("/v1/auth/login", json=body).status_code == 429
    r = c1.get("/ready").json()
    assert r["ready"] is True and r["shared_state"] == "redis" and r["degraded"] is False


def test_ready_is_503_when_the_database_is_down():
    from fastapi.testclient import TestClient
    from convertiq import api
    app = api.create_app()
    c = TestClient(app)
    assert c.get("/ready").status_code == 200
    import sqlalchemy
    orig = sqlalchemy.orm.Session.execute
    sqlalchemy.orm.Session.execute = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db down"))
    try:
        res = c.get("/ready")
    finally:
        sqlalchemy.orm.Session.execute = orig
    assert res.status_code == 503 and res.json()["ready"] is False


def test_many_workers_run_each_job_exactly_once():
    path = os.path.join(tempfile.mkdtemp(), "q.db")
    sm = make_sessionmaker(make_engine(f"sqlite:///{path}"))
    n_jobs, ran, lock = 60, [], threading.Lock()
    with sm() as s:
        for i in range(n_jobs):
            q.enqueue(s, "t", {"i": i}, f"k{i}")

    def handler(payload, ctx):
        with lock:
            ran.append(payload["i"])
        time.sleep(0.002)
    workers = [q.Worker(sm, {"t": handler}, worker_id=f"w{k}") for k in range(6)]
    threads = [threading.Thread(target=w.drain, args=(200,)) for w in workers]
    [t.start() for t in threads]; [t.join() for t in threads]
    with sm() as s:
        statuses = [j.status for j in s.scalars(select(Job))]
    assert sorted(ran) == list(range(n_jobs)) and set(statuses) == {"done"}

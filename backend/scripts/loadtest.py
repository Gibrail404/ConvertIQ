"""Load test: many stores added at once, each queuing an audit and a crawl, drained by N worker threads.

Run:  PYTHONPATH=src:. .venv/bin/python scripts/loadtest.py --stores 50 --workers 1 4
Uses a throwaway SQLite file and local fixture stores, so it measures the queue, the API and the code paths, not the network or Postgres.
For a real capacity number run it against a staging Postgres (DATABASE_URL) and real worker processes.
"""
from __future__ import annotations

import argparse
import os
import statistics
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stores", type=int, default=50)
    ap.add_argument("--workers", type=int, nargs="+", default=[1, 4])
    args = ap.parse_args()
    os.environ.update(CONVERTIQ_ALLOW_PRIVATE_FETCH="1", CONVERTIQ_WORKER="off", CONVERTIQ_CRAWL_DELAY="0")
    from fastapi.testclient import TestClient
    import evals.catalog_fixtures as cf
    from evals.agent_eval import PAGE_FLAGS
    from evals.fixtures import make_store, _Handler
    from sqlalchemy import select
    from convertiq import api, queue as q
    from convertiq.db import Job

    # one shopify-like store (120 products, with a product list the audit can read) served by a threaded server
    truth = cf.Truth(120, 4)
    handle = cf.shopify_like(truth)
    audit_store = make_store("load", [PAGE_FLAGS] * 4)

    class H(_Handler):
        routes = audit_store["routes"]
        def do_GET(self):
            from urllib.parse import parse_qs, urlparse
            u = urlparse(self.path)
            if u.path in self.routes:
                return super().do_GET()
            code, ctype, body, headers = handle(u.path, parse_qs(u.query), f"http://127.0.0.1:{self.server.server_port}")
            self.send_response(code); self.send_header("Content-Type", ctype)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers(); self.wfile.write(body.encode())
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"

    print(f"{'workers':>7} {'jobs':>5} {'done':>5} {'dead':>5} {'wall s':>7} {'jobs/s':>7} {'enqueue to finish p50/p95 s':>22} {'add-store p95 ms':>17}")
    for n_workers in args.workers:
        db = os.path.join(tempfile.mkdtemp(), "load.db")
        os.environ["DATABASE_URL"] = f"sqlite:///{db}"
        app = api.create_app()
        c = TestClient(app)
        tok = c.post("/v1/auth/signup", json={"email": "load@example.com", "password": "password123", "name": "L"}).json()["token"]
        h = {"Authorization": "Bearer " + tok}
        # the API limits each user to 20 stores and 12 crawls an hour, so spread them over several users, as real traffic would be
        users = [h]
        for i in range(1, args.stores // 10 + 1):
            users.append({"Authorization": "Bearer " + c.post("/v1/auth/signup", json={"email": f"load{i}@example.com", "password": "password123", "name": "L"}).json()["token"]})
        app.state.llm_override = None
        t0 = time.monotonic()
        add_ms, ids = [], []
        for i in range(args.stores):
            hh = users[i // 10]
            a = time.monotonic()
            st = c.post("/v1/stores", json={"url": base + f"/?s={i}"}, headers=hh)
            add_ms.append((time.monotonic() - a) * 1000)
            if st.status_code == 201:
                ids.append((st.json()["id"], hh))
        for sid, hh in ids:
            c.post(f"/v1/stores/{sid}/crawl", headers=hh)
        stop = threading.Event()
        workers = [q.Worker(app.state.worker.sm, app.state.worker.handlers) for _ in range(n_workers)]
        threads = [threading.Thread(target=w.loop, args=(stop, 0.05), daemon=True) for w in workers]
        t1 = time.monotonic()
        [t.start() for t in threads]
        while True:
            with app.state.worker.sm() as s:
                left = [j for j in s.scalars(select(Job)) if j.status in ("queued", "running")]
            if not left or time.monotonic() - t1 > 300:
                break
            time.sleep(0.2)
        wall = time.monotonic() - t1
        stop.set()
        with app.state.worker.sm() as s:
            jobs = list(s.scalars(select(Job)))
        waits = sorted((j.finished - j.created).total_seconds() for j in jobs if j.finished)
        pct = lambda xs, p: xs[min(len(xs) - 1, int(len(xs) * p))] if xs else 0
        done, dead = sum(j.status == "done" for j in jobs), sum(j.status == "dead" for j in jobs)
        add_ms.sort()
        print(f"{n_workers:>7} {len(jobs):>5} {done:>5} {dead:>5} {wall:>7.1f} {len(jobs) / wall:>7.1f} {statistics.median(waits):>10.1f}/{pct(waits, .95):<11.1f} {statistics.median(add_ms):>6.0f}/{pct(add_ms, .95):<6.0f}")
    srv.shutdown()


if __name__ == "__main__":
    sys.exit(main())

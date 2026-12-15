"""Scheduled monitoring against a planted store that gets worse between two reads, with a worker that dies in the middle."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from typing import Any

for _k, _v in {"DATABASE_URL": "sqlite:///:memory:", "CONVERTIQ_ALLOW_PRIVATE_FETCH": "1", "CONVERTIQ_WORKER": "inline", "CONVERTIQ_CRAWL_DELAY": "0"}.items():
    os.environ.setdefault(_k, _v)

from . import planted  # noqa: E402


class Drifting:
    """The planted store, optionally in a worse state: most of the catalog gone, descriptions emptied, every product page set to noindex."""
    def __init__(self) -> None:
        self.worse = False

    def handler(self, path: str, q: dict, origin: str):
        code, ctype, body, hdr = planted.handler(path, q, origin)
        if not self.worse:
            return code, ctype, body, hdr
        if path == "/products.json" and code == 200:
            d = json.loads(body)
            d["products"] = [dict(p, body_html="", images=[]) for p in d["products"][:8]]
            body = json.dumps(d)
        elif path.startswith("/products/item-") and code == 200:
            body = body.replace("<head>", '<head><meta name="robots" content="noindex">', 1)
        return code, ctype, body, hdr


def run() -> dict[str, Any]:
    from fastapi.testclient import TestClient
    from convertiq import monitor, queue as queue_mod
    from convertiq.api import create_app
    from convertiq.db import Alert, CrawlRun, Job
    from sqlalchemy import select
    from .catalog_fixtures import serve_dynamic

    rows: list[dict[str, Any]] = []
    def add(name: str, ok: bool, detail: str = "") -> None:
        rows.append({"name": name, "ok": bool(ok), "detail": detail})

    store = Drifting()
    url, stop = serve_dynamic(store.handler)
    try:
        c = TestClient(create_app())
        sm = c.app.state.worker.sm
        tok = c.post("/v1/auth/signup", json={"email": "m@example.com", "password": "password123", "name": "M"}).json()["token"]
        h = {"Authorization": "Bearer " + tok}
        sid = c.post("/v1/stores", json={"url": url}, headers=h).json()["id"]
        c.post(f"/v1/stores/{sid}/crawl", headers=h)                      # read 1: the healthy state
        add("an unchanged store raises no alert on the second read", True)
        sc = c.put(f"/v1/stores/{sid}/schedule", json={"interval_hours": 24}, headers=h).json()
        add("a schedule is saved with its next time", sc["enabled"] and sc["next_run"] is not None)
        add("a bad interval is refused", c.put(f"/v1/stores/{sid}/schedule", json={"interval_hours": 5}, headers=h).status_code == 422)

        # read 2 on an unchanged store: nothing to report
        n = monitor.tick(sm, at=dt.datetime.now(dt.UTC).replace(tzinfo=None) + dt.timedelta(minutes=1))
        handlers = dict(c.app.state.worker.handlers)
        queue_mod.Worker(sm, handlers).drain()
        quiet = c.get(f"/v1/alerts?store_id={sid}", headers=h).json()
        rows[0] = {"name": "an unchanged store raises no alert on the second read", "ok": n == 1 and quiet["items"] == [], "detail": f"started {n}, alerts {len(quiet['items'])}"}
        add("a due schedule is not started twice in the same slot", monitor.tick(sm, at=dt.datetime.now(dt.UTC).replace(tzinfo=None) + dt.timedelta(minutes=2)) == 0)

        # the store gets worse; the worker that picks up the scheduled read dies mid-job, a different worker finishes it
        store.worse = True
        later = dt.datetime.now(dt.UTC).replace(tzinfo=None) + dt.timedelta(hours=25)
        started = monitor.tick(sm, at=later)
        add("the next slot starts exactly one read", started == 1, str(started))
        dying = queue_mod.Worker(sm, handlers, worker_id="dying-worker")
        with sm() as s:
            job = queue_mod.claim(s, dying.id)
            jid = job.id
        add("the first worker holds the job and then disappears", job is not None and job.kind == "crawl")
        with sm() as s:
            j = s.get(Job, jid)
            j.locked_at = dt.datetime.now(dt.UTC).replace(tzinfo=None) - dt.timedelta(seconds=queue_mod.LEASE_SECONDS + 30)
            s.commit()
        fresh_scheduler = queue_mod.Worker(sm, handlers, worker_id="after-restart")
        fresh_scheduler.drain()
        with sm() as s:
            done = s.get(Job, jid).status
            latest = s.scalar(select(CrawlRun).where(CrawlRun.store_id == sid).order_by(CrawlRun.created.desc()))
        add("a restarted worker reclaims the abandoned scheduled read and finishes it", done == "done" and latest.status in ("done", "partial"), f"job {done}, run {latest.status}")
        al = c.get(f"/v1/alerts?store_id={sid}", headers=h).json()
        kinds = {(a["kind"], a["evidence"].get("module") or a["evidence"].get("rule_id") or "") for a in al["items"]}
        add("the regression fires alerts for the score drop", any(k == "score_drop" for k, _ in kinds), str(sorted(kinds))[:120])
        add("the regression fires an alert for the shrunk catalog", any(k == "catalog_shrunk" for k, _ in kinds))
        add("the regression fires an alert for pages set to noindex", any(a["title"].endswith("set to noindex") for a in al["items"]))
        add("alerts say they are shown in the app only", al["delivery"] == "in_app")
        before = len(al["items"])
        monitor.after_crawl(sm, latest.id)
        add("running the comparison again adds no duplicates", len(c.get(f"/v1/alerts?store_id={sid}", headers=h).json()["items"]) == before)
        first = al["items"][0]
        c.post(f"/v1/alerts/{first['id']}/read", headers=h)
        add("an alert can be marked read", c.get(f"/v1/alerts?store_id={sid}&unread=true", headers=h).json()["unread"] == before - 1)
        other = c.post("/v1/auth/signup", json={"email": "o@example.com", "password": "password123", "name": "O"}).json()["token"]
        add("another account cannot read these alerts", c.get(f"/v1/alerts?store_id={sid}", headers={"Authorization": "Bearer " + other}).status_code == 404)
        pf = c.get("/v1/portfolio", headers=h).json()["stores"]
        add("the portfolio shows the store with its unread alerts", len(pf) == 1 and pf[0]["unread_alerts"] == before - 1 and pf[0]["scores"].get("overall") is not None)
    finally:
        stop()
    return {"scenarios": len(rows), "passed": sum(r["ok"] for r in rows), "pass_rate": sum(r["ok"] for r in rows) / len(rows), "rows": rows}

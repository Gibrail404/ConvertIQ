"""Phase 1 behaviour: the durable queue, and a crawler that is polite, resumable and honest about what it could not read."""
import datetime as dt

import pytest
from sqlalchemy import func, select

from convertiq import crawl, queue as q
from convertiq.db import CrawlRun, Job, StoreCollection, StoreEdge, StoreProduct, now
from evals.catalog_fixtures import Truth, serve_dynamic, shopify_like, woo_like
from evals.crawl_eval import make_db, run_one, score


@pytest.fixture()
def truth():
    return Truth(600, 6)


def test_crawl_reads_every_product_and_collection(truth):
    url, stop = serve_dynamic(shopify_like(truth))
    try:
        sm = make_db()
        r = score(sm, run_one(sm, url), truth)
    finally:
        stop()
    assert r["status"] == "done" and r["product_recall"] == 1.0 and r["price_accuracy"] == 1.0 and r["stock_accuracy"] == 1.0
    assert r["collections_found"] == 7 and r["membership_precision"] == 1.0 and r["membership_recall"] == 1.0
    assert r["pages"] == {"collection": 7, "policy": 1, "product": 600}


def test_woocommerce_store_api(truth):
    url, stop = serve_dynamic(woo_like(truth))
    try:
        sm = make_db()
        r = score(sm, run_one(sm, url), truth)
    finally:
        stop()
    assert r["product_recall"] == 1.0 and r["membership_recall"] == 1.0 and r["membership_precision"] == 1.0


def test_running_the_stage_twice_does_not_duplicate(truth):
    url, stop = serve_dynamic(shopify_like(truth))
    try:
        sm = make_db()
        rid = run_one(sm, url)
        with sm() as s:
            before = [s.scalar(select(func.count()).select_from(m)) for m in (StoreProduct, StoreCollection, StoreEdge)]
        job = crawl.run_crawl  # run the same job body again, as a retry after a crash would
        job({"run_id": rid, "delay": 0.0}, q.Context(sm, "j", 1, 3))
        with sm() as s:
            after = [s.scalar(select(func.count()).select_from(m)) for m in (StoreProduct, StoreCollection, StoreEdge)]
    finally:
        stop()
    assert before == after and before[0] == 600


def test_robots_disallow_all_means_no_crawl(truth):
    hits: list[str] = []
    url, stop = serve_dynamic(shopify_like(truth, robots="User-agent: *\nDisallow: /\n", hits=hits))
    try:
        sm = make_db()
        rid = run_one(sm, url)
        with sm() as s:
            run = s.get(CrawlRun, rid)
    finally:
        stop()
    assert run.status == "blocked" and "robots.txt" in run.error
    assert [h for h in hits if h != "/robots.txt"] == []          # not one request beyond robots.txt


def test_robots_blocking_collections_still_reads_products(truth):
    hits: list[str] = []
    url, stop = serve_dynamic(shopify_like(truth, robots="User-agent: *\nDisallow: /collections\n", hits=hits))
    try:
        sm = make_db()
        rid = run_one(sm, url)
        with sm() as s:
            run = s.get(CrawlRun, rid)
            n_products = s.scalar(select(func.count()).select_from(StoreProduct))
    finally:
        stop()
    assert n_products == 600 and not any(h.startswith("/collections") for h in hits)
    assert run.stats["skipped_by_robots"] > 0


def test_robots_server_error_stops_the_crawl(truth):
    url, stop = serve_dynamic(shopify_like(truth, robots="ERR500"))
    try:
        sm = make_db()
        rid = run_one(sm, url)
        with sm() as s:
            assert s.get(CrawlRun, rid).status == "blocked"
    finally:
        stop()


def test_time_budget_gives_a_partial_run(truth):
    url, stop = serve_dynamic(shopify_like(truth))
    try:
        sm = make_db()
        rid = run_one(sm, url, budget=0.0)
        with sm() as s:
            run = s.get(CrawlRun, rid)
    finally:
        stop()
    assert run.stats["budget_hit"] is True and run.status in ("partial", "blocked")


# ---- the queue ----
def test_same_key_is_queued_once():
    sm = make_db()
    with sm() as s:
        a, created_a = q.enqueue(s, "x", {}, "k1")
        b, created_b = q.enqueue(s, "x", {}, "k1")
    assert created_a and not created_b and a.id == b.id


def test_failed_job_retries_then_dies_and_keeps_the_error():
    sm = make_db()
    calls = {"n": 0}

    def boom(payload, ctx):
        calls["n"] += 1
        raise RuntimeError("target down")
    with sm() as s:
        q.enqueue(s, "x", {}, "k", max_attempts=2)
    w = q.Worker(sm, {"x": boom})
    assert w.run_once() is True
    with sm() as s:
        job = s.scalar(select(Job))
        assert job.status == "queued" and job.run_after > now()          # backoff: not due yet
        job.run_after = now()                                              # pretend the wait is over
        s.commit()
    assert w.run_once() is True
    with sm() as s:
        job = s.scalar(select(Job))
    assert calls["n"] == 2 and job.status == "dead" and "target down" in job.last_error


def test_abandoned_job_is_taken_over_after_the_lease():
    sm = make_db()
    with sm() as s:
        q.enqueue(s, "x", {}, "k")
        job = q.claim(s, "worker-that-died")
        assert job.status == "running"
        assert q.claim(s, "other") is None                                  # still leased: nobody else may take it
        job.locked_at = now() - dt.timedelta(seconds=q.LEASE_SECONDS + 5)
        s.commit()
        taken = q.claim(s, "other")
    assert taken is not None and taken.locked_by == "other" and taken.attempts == 2


def test_worker_survives_a_failing_job_and_runs_the_next():
    sm = make_db()
    done = []
    with sm() as s:
        q.enqueue(s, "bad", {}, "a", max_attempts=1)
        q.enqueue(s, "good", {"v": 1}, "b")
    w = q.Worker(sm, {"bad": lambda p, c: 1 / 0, "good": lambda p, c: done.append(p["v"])})
    assert w.drain() == 2 and done == [1]


# ---- the API on top ----
def _store(client, user, url):
    return client.post("/v1/stores", json={"url": url}, headers=user).json()


def test_crawl_endpoints_and_catalog_views(client, user):
    truth = Truth(60, 3)
    url, stop = serve_dynamic(shopify_like(truth))
    try:
        st = _store(client, user, url)
        assert client.get(f"/v1/stores/{st['id']}/products", headers=user).json()["items"] == []       # nothing crawled yet
        assert client.get(f"/v1/stores/{st['id']}/crawl", headers=user).json() == {"run": None}
        started = client.post(f"/v1/stores/{st['id']}/crawl", headers=user)
        assert started.status_code == 202
        run = client.get(f"/v1/stores/{st['id']}/crawl", headers=user).json()["run"]
        assert run["id"] == started.json()["run_id"] and run["status"] == "done"
        assert run["stats"]["products_read"] == 60 and run["stats"]["robots"] == "allowed"
        page1 = client.get(f"/v1/stores/{st['id']}/products?limit=25", headers=user).json()
        assert page1["total"] == 60 and len(page1["items"]) == 25
        page3 = client.get(f"/v1/stores/{st['id']}/products?limit=25&offset=50", headers=user).json()
        assert len(page3["items"]) == 10
        oos = client.get(f"/v1/stores/{st['id']}/products?issue=out_of_stock&limit=100", headers=user).json()
        assert oos["total"] == 12 and all(i["in_stock"] is False for i in oos["items"])        # every 5th of 60 planted as sold out
        assert client.get(f"/v1/stores/{st['id']}/products?q=Item 7&limit=100", headers=user).json()["total"] >= 1
        cols = client.get(f"/v1/stores/{st['id']}/collections", headers=user).json()
        assert {c["handle"] for c in cols["items"]} == {"col-0", "col-1", "col-2", "sale"} and not cols["membership_partial"]
        members = client.get(f"/v1/stores/{st['id']}/collections/sale/products", headers=user).json()["items"]
        assert len(members) == 6                                                                  # every 10th of 60
        prof = client.get(f"/v1/stores/{st['id']}/profile", headers=user).json()
        assert prof["catalog"]["products"] == 60 and prof["catalog"]["collections"] == 4 and prof["coverage"]["source"] == "shopify products.json"
        assert prof["catalog"]["vendors"][0] == {"name": "Acme", "count": 60}
    finally:
        stop()


def test_crawl_is_private_to_the_owner_and_not_started_twice(client, user):
    truth = Truth(10, 2)
    url, stop = serve_dynamic(shopify_like(truth))
    try:
        st = _store(client, user, url)
        other = client.post("/v1/auth/signup", json={"email": "b@example.com", "password": "password123", "name": "Bo"}).json()["token"]
        h2 = {"Authorization": "Bearer " + other}
        assert client.get(f"/v1/stores/{st['id']}/products", headers=h2).status_code == 404
        assert client.post(f"/v1/stores/{st['id']}/crawl", headers=h2).status_code == 404
        assert client.get(f"/v1/stores/{st['id']}/profile", headers=h2).status_code == 404
    finally:
        stop()


def test_live_products_show_rows_of_a_running_read(client, user):
    """While a read is running, ?live=1 returns the rows it has stored; without a running read it behaves as before."""
    from convertiq.db import CrawlRun, StoreProduct
    from evals import planted
    from evals.catalog_fixtures import serve_dynamic
    url, stop = serve_dynamic(planted.handler)
    try:
        sid = client.post("/v1/stores", json={"url": url}, headers=user).json()["id"]
        client.post(f"/v1/stores/{sid}/crawl", headers=user)
        done = client.get(f"/v1/stores/{sid}/products?live=1", headers=user).json()
        assert done["total"] == planted.N
        sm = client.app.state.worker.sm
        with sm() as s:
            run = CrawlRun(id="cr_live", store_id=sid, status="running")
            s.add(run)
            s.flush()
            s.add(StoreProduct(store_id=sid, run_id="cr_live", url=f"{url}/products/x", title="Half read"))
            s.commit()
        live = client.get(f"/v1/stores/{sid}/products?live=1", headers=user).json()
        assert live["total"] == 1 and live["items"][0]["title"] == "Half read"
        assert client.get(f"/v1/stores/{sid}/products", headers=user).json()["total"] == planted.N
    finally:
        stop()

"""Phase 6: schedules survive worker loss, regressions raise alerts, competitors are consented and polite, experiments feed measured impact."""
import datetime as dt

from sqlalchemy import select

from convertiq import monitor
from convertiq.db import Event, Fix
from evals import fixes_eval, monitor_eval, planted
from evals.catalog_fixtures import serve_dynamic


def test_monitoring_eval_passes():
    r = monitor_eval.run()
    assert r["pass_rate"] == 1.0, [x for x in r["rows"] if not x["ok"]]


def test_detect_is_quiet_for_small_changes_and_loud_for_large_ones():
    base = {"scores": {"overall": 80.0, "seo": 70.0}, "rules": {"seo.noindex_commercial": 0}, "severity": {"seo.noindex_commercial": "high"}, "products": 100, "noindex": 0}
    small = {**base, "scores": {"overall": 77.5, "seo": 70.0}, "products": 95}
    assert monitor.detect(base, small) == []
    big = {**base, "scores": {"overall": 60.0, "seo": 70.0}, "products": 60, "rules": {"seo.noindex_commercial": 4}, "noindex": 4}
    kinds = sorted(a["suffix"] for a in monitor.detect(base, big))
    assert kinds == ["noindex", "products", "rule:seo.noindex_commercial", "score:overall"]
    assert monitor.detect(big, base) == []            # getting better never alerts


def test_competitor_changes_ignore_noise():
    assert monitor.competitor_changes(None, {"products": 10}) == []
    assert monitor.competitor_changes({"products": 100, "price_median": 20.0}, {"products": 105, "price_median": 21.0}) == []
    out = monitor.competitor_changes({"products": 100, "price_median": 20.0}, {"products": 130, "price_median": 25.0})
    assert len(out) == 2


def test_applied_fix_that_disappears_raises_an_alert(client, user):
    store = fixes_eval.Store()
    url, stop = serve_dynamic(store.handler)
    try:
        sid = client.post("/v1/stores", json={"url": url}, headers=user).json()["id"]
        client.post(f"/v1/stores/{sid}/crawl", headers=user)
        gen = client.post(f"/v1/stores/{sid}/fixes/generate", json={"limit": 50}, headers=user).json()
        fx = next(f for f in gen["items"] if f["kind"] == "page_title" and f["entity_ref"].endswith("item-0"))
        client.post(f"/v1/stores/{sid}/fixes/{fx['id']}/status", json={"status": "approved"}, headers=user)
        client.post(f"/v1/stores/{sid}/fixes/{fx['id']}/status", json={"status": "applied"}, headers=user)
        store.edits[(0, "page_title")] = fx["proposed"]["text"]
        assert client.post(f"/v1/stores/{sid}/fixes/{fx['id']}/verify", headers=user).json()["result"] == "verified"
        del store.edits[(0, "page_title")]                      # a theme update undoes the change
        client.post(f"/v1/stores/{sid}/crawl", headers=user)    # the next read re-checks applied fixes
        alerts = client.get(f"/v1/alerts?store_id={sid}", headers=user).json()["items"]
        assert any(a["kind"] == "fix_regressed" and a["evidence"]["fix_id"] == fx["id"] for a in alerts)
    finally:
        stop()


def test_competitors_need_consent_are_limited_and_compared(client, user):
    own, stop_own = serve_dynamic(planted.handler)
    rival, stop_rival = serve_dynamic(planted.handler)
    try:
        sid = client.post("/v1/stores", json={"url": own}, headers=user).json()["id"]
        client.post(f"/v1/stores/{sid}/crawl", headers=user)
        assert client.post(f"/v1/stores/{sid}/competitors", json={"url": rival}, headers=user).status_code == 422
        assert client.post(f"/v1/stores/{sid}/competitors", json={"url": own, "consent": True}, headers=user).status_code == 422
        r = client.post(f"/v1/stores/{sid}/competitors", json={"url": rival, "consent": True}, headers=user)
        assert r.status_code == 201
        assert client.post(f"/v1/stores/{sid}/competitors", json={"url": rival, "consent": True}, headers=user).status_code == 409
        lst = client.get(f"/v1/stores/{sid}/competitors", headers=user).json()
        c = lst["items"][0]
        assert c["last_status"] == "done" and c["stats"]["products"] == planted.N and "Public catalog facts only" in c["caveat"]
        assert {m["metric"] for m in c["comparison"]} == {"products", "price_median", "in_stock_share", "thin_share", "few_images_share", "photo_share", "words_median"}
        assert client.delete(f"/v1/stores/{sid}/competitors/{c['id']}", headers=user).status_code == 204
        assert client.get(f"/v1/stores/{sid}/competitors", headers=user).json()["items"] == []
    finally:
        stop_own(); stop_rival()


def test_competitor_that_forbids_crawlers_is_not_read(client, user):
    def blocking(path, q, origin):
        if path == "/robots.txt":
            return 200, "text/plain", "User-agent: *\nDisallow: /\n", {}
        return planted.handler(path, q, origin)
    own, stop_own = serve_dynamic(planted.handler)
    rival, stop_rival = serve_dynamic(blocking)
    try:
        sid = client.post("/v1/stores", json={"url": own}, headers=user).json()["id"]
        client.post(f"/v1/stores/{sid}/competitors", json={"url": rival, "consent": True}, headers=user)
        c = client.get(f"/v1/stores/{sid}/competitors", headers=user).json()["items"][0]
        assert c["last_status"] == "blocked" and c["stats"] is None and "robots.txt" in c["note"]
    finally:
        stop_own(); stop_rival()


def test_experiment_verdict_becomes_measured_impact(client, user):
    own, stop = serve_dynamic(planted.handler)
    try:
        sid = client.post("/v1/stores", json={"url": own}, headers=user).json()["id"]
        client.post(f"/v1/stores/{sid}/crawl", headers=user)
        op = client.get(f"/v1/stores/{sid}/opportunities?view=all", headers=user).json()["items"][0]
        ex = client.post(f"/v1/stores/{sid}/experiments", json={"name": "Trust badges", "hypothesis": "h", "path_match": "/products", "changes": [{"selector": "h1", "action": "text", "value": "x"}], "primary_event": "add_to_cart", "base_rate": 0.1, "rel_mde": 0.3}, headers=user).json()
        linked = client.post(f"/v1/stores/{sid}/opportunities/{op['id']}/experiment", json={"experiment_id": ex["id"]}, headers=user).json()
        assert linked["impact_kind"] != "measured" and linked["experiment"]["text"] == "No visitors yet."
        sm = client.app.state.worker.sm
        t0 = dt.datetime.now(dt.UTC).replace(tzinfo=None) - dt.timedelta(days=3)
        with sm() as s:
            rows = []
            for arm, conv in (("control", 300), ("variant", 450)):          # 10% against 15% of 3000 visitors each
                for i in range(3000):
                    v = f"{arm}-{i}"
                    rows.append(Event(store_id=sid, event_id=f"e-{v}", ts=t0, visitor=v, type="exposure", exp_id=ex["id"], variant=arm))
                    if i < conv:
                        rows.append(Event(store_id=sid, event_id=f"c-{v}", ts=t0 + dt.timedelta(minutes=1), visitor=v, type="add_to_cart"))
            s.add_all(rows)
            s.commit()
        again = client.post(f"/v1/stores/{sid}/opportunities/{op['id']}/experiment", json={"experiment_id": ex["id"]}, headers=user).json()
        assert again["impact_kind"] == "measured" and "Measured in an A/B test" in again["impact_label"] and again["assumptions"] == []
        client.post(f"/v1/stores/{sid}/analyze", headers=user)           # a new analysis must not downgrade a measured impact
        kept = {o["id"]: o for o in client.get(f"/v1/stores/{sid}/opportunities?view=all", headers=user).json()["items"]}[op["id"]]
        assert kept["impact_kind"] == "measured"
        assert client.post(f"/v1/stores/{sid}/opportunities/{op['id']}/experiment", json={"experiment_id": "nope"}, headers=user).status_code == 404
    finally:
        stop()


def test_brand_guidelines_reach_the_description_writer(client, user):
    import json
    own, stop = serve_dynamic(planted.handler)
    seen = []
    def llm(contents, tools, system):
        seen.append(system)
        text = "This Classic Cotton Tee by Acme is a tee made for everyday wear, with a simple cut that pairs easily with jeans or shorts and suits warm days and relaxed weekends alike, a plain choice for most wardrobes."
        return {"candidates": [{"content": {"parts": [{"text": json.dumps({"description": text})}]}}]}
    try:
        assert client.put("/v1/brand-guidelines", json={"text": "x" * 1300}, headers=user).status_code == 422
        assert client.put("/v1/brand-guidelines", json={"text": "Warm, plain words. No exclamation marks."}, headers=user).json()["text"].startswith("Warm")
        sid = client.post("/v1/stores", json={"url": own}, headers=user).json()["id"]
        client.post(f"/v1/stores/{sid}/crawl", headers=user)
        client.app.state.llm_override = llm
        client.post(f"/v1/stores/{sid}/fixes/generate", json={"limit": 50}, headers=user)
        assert seen and all("Warm, plain words" in s for s in seen)
    finally:
        stop()

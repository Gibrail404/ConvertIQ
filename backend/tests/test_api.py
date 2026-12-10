import time

from convertiq.audit import run_audit


def test_audit_reads_a_store(store_url):
    r = run_audit(store_url)
    assert r["platform"] == "shopify" and r["catalog"]["products_read"] == 2 and r["pages_sampled"] == 2
    by = {c["id"]: c for c in r["checks"]}
    assert by["reviews"]["passed"] == 1 and by["shipping"]["passed"] == 1 and by["structured_data"]["passed"] == 1
    assert r["score"] is not None and 0 < r["score"] < 100
    assert any(x["check_id"] == "reviews" for x in r["recommendations"])


def test_auth_and_isolation(client, store_url):
    assert client.get("/v1/stores").status_code == 401
    a = client.post("/v1/auth/signup", json={"email": "a@example.com", "password": "password123"}).json()["token"]
    b = client.post("/v1/auth/signup", json={"email": "b@example.com", "password": "password123"}).json()["token"]
    assert client.post("/v1/auth/signup", json={"email": "a@example.com", "password": "password123"}).status_code == 409
    assert client.post("/v1/auth/login", json={"email": "a@example.com", "password": "wrongpass1"}).status_code == 401
    ha, hb = {"Authorization": "Bearer " + a}, {"Authorization": "Bearer " + b}
    sid = client.post("/v1/stores", json={"url": store_url}, headers=ha).json()["id"]
    assert client.get(f"/v1/stores/{sid}", headers=hb).status_code == 404            # another user cannot see it
    assert client.get(f"/v1/stores/{sid}", headers=ha).json()["audit"]["status"] == "done"
    assert client.get(f"/v1/stores/{sid}/audit", headers=ha).json()["result"]["platform"] == "shopify"
    assert len(client.get(f"/v1/stores/{sid}/recommendations", headers=ha).json()) >= 1


def test_collect_is_idempotent_and_public(client, user, store_url):
    st = client.post("/v1/stores", json={"url": store_url}, headers=user).json()
    ev = {"key": st["public_key"], "events": [{"event_id": "e1", "visitor": "v1", "type": "pageview"}, {"event_id": "e1", "visitor": "v1", "type": "pageview"}, {"event_id": "e2", "visitor": "v1", "type": "bogus"}]}
    import json
    r = client.post("/v1/collect", content=json.dumps(ev), headers={"Origin": "https://some-store.com", "Content-Type": "text/plain"})
    assert r.json()["accepted"] == 1 and r.headers["access-control-allow-origin"] == "*"
    assert client.post("/v1/collect", content=json.dumps(ev)).json()["accepted"] == 0         # re-sent: nothing new
    assert client.post("/v1/collect", content=json.dumps({**ev, "key": "nope"})).status_code == 404
    assert client.get(f"/v1/stores/{st['id']}", headers=user).json()["snippet_seen"]


def test_private_api_not_open_to_random_origins(client, user):
    r = client.get("/v1/me", headers={**user, "Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers
    r = client.get("/v1/me", headers={**user, "Origin": "http://localhost:3000"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_experiment_end_to_end(client, user, store_url):
    import json, datetime as dt
    st = client.post("/v1/stores", json={"url": store_url}, headers=user).json()
    ex = client.post(f"/v1/stores/{st['id']}/experiments", headers=user, json={"name": "Shipping line", "path_match": "/products", "base_rate": 0.05, "rel_mde": 0.2,
                     "changes": [{"selector": "button", "action": "text", "value": "Add to cart, free shipping"}]}).json()
    assert client.post(f"/v1/experiments/{ex['id']}/start", headers=user).json()["status"] == "running"
    seen = {"control": 0, "variant": 0}
    events = []
    for i in range(600):
        v = f"visitor{i}"
        a = client.get("/v1/assign", params={"key": st["public_key"], "vid": v, "path": "/products/good"}).json()["experiments"]
        assert a[0]["id"] == ex["id"]
        assert client.get("/v1/assign", params={"key": st["public_key"], "vid": v, "path": "/products/good"}).json()["experiments"][0]["variant"] == a[0]["variant"]
        var = a[0]["variant"]; seen[var] += 1
        t0 = dt.datetime.now(dt.timezone.utc).isoformat()
        events.append({"event_id": f"x{i}", "visitor": v, "type": "exposure", "exp_id": ex["id"], "variant": var, "ts": t0})
        if (i % 4 == 0 and var == "variant") or (i % 10 == 0 and var == "control"):
            events.append({"event_id": f"c{i}", "visitor": v, "type": "add_to_cart", "ts": dt.datetime.now(dt.timezone.utc).isoformat()})
    for i in range(0, len(events), 150):                      # the server takes at most 200 events per request
        client.post("/v1/collect", content=json.dumps({"key": st["public_key"], "events": events[i:i + 150]}))
    got = client.get(f"/v1/experiments/{ex['id']}", headers=user).json()
    assert got["visitors"]["control"] == seen["control"] and got["visitors"]["variant"] == seen["variant"]
    assert got["verdict"]["numbers_verified"] is True and got["verdict"]["decision"] in ("keep_running", "ship")
    assert client.post(f"/v1/experiments/{ex['id']}/start", headers=user).status_code == 409
    ov = client.get("/v1/overview", headers=user).json()
    assert ov["stores"] == 1 and ov["experiments"]["running"] == 1


def test_recommendation_approval_creates_draft_test(client, user, store_url):
    st = client.post("/v1/stores", json={"url": store_url}, headers=user).json()
    rec = client.get(f"/v1/stores/{st['id']}/recommendations", headers=user).json()[0]
    out = client.post(f"/v1/recommendations/{rec['id']}/approve", headers=user).json()
    assert out["status"] == "approved"
    ex = client.get(f"/v1/experiments/{out['experiment_id']}", headers=user).json()
    assert ex["status"] == "draft"                                              # approval does not start anything
    assert client.post(f"/v1/recommendations/{rec['id']}/approve", headers=user).status_code == 409


def test_bad_store_urls_rejected(client, user, monkeypatch):
    monkeypatch.setenv("CONVERTIQ_ALLOW_PRIVATE_FETCH", "")
    for bad in ["http://127.0.0.1", "ftp://x.com", "not a url", "http://169.254.169.254"]:
        assert client.post("/v1/stores", json={"url": bad}, headers=user).status_code == 422


def test_connector_mocked_and_secret_never_returned(client, user, store_url, monkeypatch):
    from convertiq import connectors
    seen = {}
    def fake_get(url, headers=None, auth=None):
        seen["headers"] = headers
        if "orders.json" in url:
            return {"orders": [{"total_price": "10.50", "currency": "USD"}, {"total_price": "20.00", "currency": "USD"}]}
        return {"count": 7}
    monkeypatch.setattr(connectors, "_get", fake_get)
    st = client.post("/v1/stores", json={"url": store_url}, headers=user).json()
    r = client.post(f"/v1/stores/{st['id']}/connect", headers=user, json={"kind": "shopify", "shop": "demo-shop.myshopify.com", "secret": "shpat_secret"})
    assert r.status_code == 200 and r.json()["summary"] == {"orders": 2, "revenue": 30.5, "currency": "USD", "products": 7, "days": 30, "capped": False}
    assert seen["headers"]["X-Shopify-Access-Token"] == "shpat_secret"
    assert "shpat_secret" not in client.get(f"/v1/stores/{st['id']}", headers=user).text       # never echoed back
    assert client.post(f"/v1/stores/{st['id']}/connect", headers=user, json={"kind": "shopify", "shop": "evil.com", "secret": "x"}).status_code == 422
    assert client.delete(f"/v1/stores/{st['id']}/connector", headers=user).json()["ok"]


def _fake_llm(script):
    calls = {"n": 0}
    def llm(contents, tools, system):
        i = calls["n"]; calls["n"] += 1
        return script[min(i, len(script) - 1)]
    llm.calls = calls
    return llm


def test_agent_writes_recommendations_and_guard_drops_invented_numbers(client, user, store_url):
    import json
    good = {"check_id": "reviews", "title": "Show reviews above the add to cart button", "rationale": "No review stars appear near the button on the mug page.", "test": "Add a star rating under the title and watch add to cart rate.", "severity": "high", "evidence_urls": [store_url + "/products/mug.html"]}
    invented = {"check_id": "shipping", "title": "Promise delivery in 2 days", "rationale": "This will lift sales by 37.5%.", "test": "Show the banner.", "severity": "high", "evidence_urls": []}
    script = [{"candidates": [{"content": {"parts": [{"functionCall": {"name": "read_page", "args": {"url": store_url + "/products/mug.html"}}}]}}]},
              {"candidates": [{"content": {"parts": [{"text": json.dumps([good, invented])}]}}]}]
    llm = _fake_llm(script)
    client.app.state.llm_override = llm
    st = client.post("/v1/stores", json={"url": store_url}, headers=user).json()
    recs = client.get(f"/v1/stores/{st['id']}/recommendations", headers=user).json()
    assert llm.calls["n"] == 4                                     # tool call, answer, then two repair rounds (the model keeps the invented number, so it is dropped)
    assert [r["title"] for r in recs] == ["Show reviews above the add to cart button"]   # invented 37.5% was rejected
    assert recs[0]["evidence"]["source"] == "agent" and recs[0]["status"] == "pending"


def test_agent_failure_falls_back_to_rules(client, user, store_url):
    client.app.state.llm_override = _fake_llm([{"candidates": [{"content": {"parts": [{"text": "not json"}]}}]}])
    st = client.post("/v1/stores", json={"url": store_url}, headers=user).json()
    recs = client.get(f"/v1/stores/{st['id']}/recommendations", headers=user).json()
    assert recs and all(r["evidence"]["source"] == "rules" for r in recs)


def test_preview_approve_and_per_store_metrics(client, user, store_url):
    import json
    page = store_url + "/products/good"
    ch = {"page_url": page, "selector": "button", "action": "append", "value": "<p>Free returns</p><script>alert(1)</script><img src=x onerror=alert(1)>"}
    good = {"check_id": "returns", "title": "Add a returns note under the button", "rationale": "The mug page has no returns note near the button.", "test": "Show a returns line and watch add to cart rate.", "severity": "high", "evidence_urls": [page], "change": ch}
    bad_sel = {**good, "title": "Bad selector one", "change": {**ch, "selector": "#does-not-exist"}}
    client.app.state.llm_override = _fake_llm([{"candidates": [{"content": {"parts": [{"text": json.dumps([good, bad_sel])}]}}]}])
    st = client.post("/v1/stores", json={"url": store_url}, headers=user).json()
    recs = {r["title"]: r for r in client.get(f"/v1/stores/{st['id']}/recommendations", headers=user).json()}
    assert "change" in recs["Add a returns note under the button"]["evidence"]
    bad = recs["Bad selector one"]["evidence"]
    assert bad.get("change_kind") == "template" and bad["change"]["selector"] != "#does-not-exist"      # the agent's bad selector is dropped, an example placement stands in
    rid = recs["Add a returns note under the button"]["id"]
    after = client.get(f"/v1/preview/{rid}?view=after")
    before = client.get(f"/v1/preview/{rid}?view=before")
    assert "Free returns" in after.text and "Free returns" not in before.text
    assert "<script" not in after.text.lower() and "onerror" not in after.text.lower()
    assert "script-src 'none'" in after.headers["content-security-policy"]
    ex = client.post(f"/v1/recommendations/{rid}/approve", headers=user).json()
    e = client.get(f"/v1/experiments/{ex['experiment_id']}", headers=user).json()
    assert e["changes"][0]["selector"] == "button" and e["path_match"] == "/products/" and e["status"] == "draft"
    ov = client.get("/v1/overview?days=30", headers=user).json()
    assert ov["by_store"][0]["id"] == st["id"] and ov["by_store"][0]["visitors"] == 0 and ov["by_store"][0]["snippet_seen"] is None
    one = client.get(f"/v1/overview?days=30&store_id={st['id']}", headers=user).json()
    assert one["scope"] == st["id"] and len(one["audits"]) == 1 and len(one["by_store"]) == 1
    assert client.get("/v1/overview?store_id=st_nope", headers=user).status_code == 404


def test_visibility_guess():
    from bs4 import BeautifulSoup
    from convertiq.preview import likely_visible, pick
    soup = BeautifulSoup('<div class="px-5 md:hidden"><div class="hidden md:block"><button class="x">a</button></div></div>'
                         '<div class="hidden md:block"><button class="x">b</button></div><button class="x" hidden>c</button>', "lxml")
    assert [likely_visible(b) for b in soup.select("button")] == [False, True, False]
    assert pick(soup, "button.x").get_text() == "b"


def test_magento_detected_and_catalog_read(monkeypatch):
    from convertiq import catalog as cat
    from convertiq.platform import detect
    d = detect('<html data-media-backend="https://x.test/media/"><script src="/RootCmp_CMS_PAGE.1.js"></script>', {})
    assert d.platform == "magento"
    item = {"name": "Shoe", "url_key": "shoe-1", "url_suffix": ".html", "stock_status": "IN_STOCK", "rating_summary": 80, "review_count": 3,
            "small_image": {"url": "https://x.test/media/a.jpg"}, "media_gallery": [{"url": "u1"}, {"url": "u2"}],
            "description": {"html": "<p>one two three</p>"}, "short_description": {"html": ""},
            "price_range": {"minimum_price": {"final_price": {"value": "1499", "currency": "INR"}}}}
    monkeypatch.setattr(cat, "_json", lambda url: {"data": {"products": {"items": [item]}}})
    p = cat.magento_products("https://x.test")[0]
    assert (p.url, p.price, p.currency, p.images, p.rating, p.description_words, p.in_stock) == ("https://x.test/shoe-1.html", 1499.0, "INR", 2, 4.0, 3, True)


def test_platform_is_never_unknown():
    from convertiq.platform import detect
    assert detect("<html><body>hi</body></html>", {}).platform == "custom"
    assert detect("<script id='__NEXT_DATA__'></script>", {}).label == "Custom-built store"
    assert detect("<html>/on/demandware.store/Sites-x</html>", {}).platform == "salesforce"
    assert detect("<html><p>vtex</p>", {}).platform == "custom"                         # one stray word is not enough
    assert detect("<html>x</html>", {"X-Vtex-Cache": "hit"}).platform == "vtex"
    assert detect("<link href='/wp-content/x.css'>", {}).platform == "wordpress"


def test_every_visual_recommendation_gets_a_preview(client, user, store_url):
    st = client.post("/v1/stores", json={"url": store_url}, headers=user).json()
    recs = client.get(f"/v1/stores/{st['id']}/recommendations", headers=user).json()
    with_change = [r for r in recs if r["evidence"].get("change")]
    assert with_change and all(r["evidence"].get("change_kind") == "template" for r in with_change)
    r = with_change[0]
    assert client.get(f"/v1/preview/{r['id']}?view=after").status_code == 200
    ex = client.post(f"/v1/recommendations/{r['id']}/approve", headers=user).json()["experiment_id"]
    assert client.get(f"/v1/experiments/{ex}", headers=user).json()["changes"] == []      # placeholder wording never goes live


def test_own_gemini_key_and_real_usage(client, user, store_url, monkeypatch):
    import json
    from convertiq import agent as ag
    client.app.state.key_check = lambda k: (True, "")
    u0 = client.get("/v1/usage", headers=user).json()
    assert u0["state"] == "no_key" and u0["has_key"] is False and u0["total_tokens"] == 0
    assert client.put("/v1/settings/llm-key", json={"api_key": "sk-" + "x" * 40}, headers=user).status_code == 422       # not a Gemini key
    key = "AIza" + "a" * 35
    u1 = client.put("/v1/settings/llm-key", json={"api_key": key}, headers=user).json()
    assert u1["state"] == "ok" and u1["key_last4"] == key[-4:] and key not in json.dumps(u1)

    # a real-looking Google answer: the audit must record exactly the tokens Google reports
    calls = [{"model": "m", "status": 200, "prompt_tokens": 120, "output_tokens": 30, "total_tokens": 150}]
    monkeypatch.setattr(ag, "gemini_llm", lambda k, m, fallback="x", on_call=None: (lambda c, t, s_: (on_call and [on_call(x) for x in calls]) and {"candidates": [{"content": {"parts": [{"text": "[]"}]}}]}))
    client.post("/v1/stores", json={"url": store_url}, headers=user)
    u2 = client.get("/v1/usage", headers=user).json()
    assert u2["total_tokens"] == 150 and u2["prompt_tokens"] == 120 and u2["calls"] >= 1

    # a quota error from Google flips the state and carries Google's own reset time
    calls[:] = [{"model": "m", "status": 429, "reason": "quota", "retry_seconds": 40, "daily": False}]
    client.post("/v1/stores", json={"url": store_url}, headers=user)
    u3 = client.get("/v1/usage", headers=user).json()
    assert u3["state"] == "limited" and u3["retry_at"]
    assert client.delete("/v1/settings/llm-key", headers=user).json()["state"] == "no_key"
    assert client.get("/v1/usage").status_code == 401


def test_quota_info_parses_googles_error():
    from convertiq.agent import quota_info
    body = {"error": {"code": 429, "message": "You exceeded your current quota", "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]},
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "37s"}]}}
    q = quota_info(429, body)
    assert q["daily"] is True and q["retry_seconds"] == 38 and "quota" in q["reason"]
    assert quota_info(500, {})["retry_seconds"] is None

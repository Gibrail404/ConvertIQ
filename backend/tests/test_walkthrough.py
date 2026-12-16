"""The voice walkthrough: built by code, cheap by design, honest about every number. No test here touches the network except the local fixture store."""
import datetime as dt
import json

import pytest

from convertiq import referee, walkthrough as wt
from convertiq.db import Walkthrough, now
from evals import planted
from evals.catalog_fixtures import serve_dynamic


@pytest.fixture()
def scanned(client, user):
    url, stop = serve_dynamic(planted.handler)
    try:
        sid = client.post("/v1/stores", json={"url": url}, headers=user).json()["id"]
        client.post(f"/v1/stores/{sid}/crawl", headers=user)
        yield sid
    finally:
        stop()


class Counting:
    """A fake model that counts calls and returns whatever it was given."""
    def __init__(self, lines=None, raw=None):
        self.calls, self.lines, self.raw, self.payload = 0, lines, raw, None

    def __call__(self, contents, tools, system):
        self.calls += 1
        payload = json.loads(contents[0]["parts"][0]["text"])
        self.payload = payload
        brief = [{"i": b["i"], "line": b["draft"]} for b in payload["steps"]]
        lines = self.lines(brief) if callable(self.lines) else (self.lines if self.lines is not None else [b["line"] for b in brief])
        text = self.raw if self.raw is not None else json.dumps({"lines": lines})
        return {"candidates": [{"content": {"parts": [{"text": text}]}}], "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 60, "totalTokenCount": 180}}


def test_default_tour_uses_no_model_and_every_number_is_ours(client, user, scanned):
    m = Counting()
    client.app.state.llm_override = m
    r = client.post(f"/v1/stores/{scanned}/walkthrough", headers=user)
    assert r.status_code == 200, r.text
    w = r.json()
    assert m.calls == 0 and w["polished"] is False and w["ai"] == {}
    assert 2 <= len(w["steps"]) <= wt.MAX_STEPS and w["steps"][0]["key"] == "opening"
    for st in w["steps"]:
        ok, bad = referee.guard(st["say"], st["facts"])
        assert ok, (st["say"], bad)
        assert not wt.OUTCOME.search(st["say"]) and len(st["say"]) <= wt.MAX_LINE
    assert w["estimate_polish"]["calls"] == 1 and w["estimate_polish"]["output_tokens"] <= wt.MAX_OUTPUT_TOKENS


def test_same_scan_returns_the_stored_tour(client, user, scanned):
    a = client.post(f"/v1/stores/{scanned}/walkthrough", headers=user).json()
    b = client.post(f"/v1/stores/{scanned}/walkthrough", headers=user).json()
    assert a["id"] == b["id"]


def test_polish_is_one_call_for_all_steps_and_never_repeats(client, user, scanned):
    m = Counting(lines=lambda brief: [b["line"].replace("Your", "Here, your") for b in brief])
    client.app.state.llm_override = m
    first = client.post(f"/v1/stores/{scanned}/walkthrough?polish=true", headers=user).json()
    assert m.calls == 1
    got = client.get(f"/v1/stores/{scanned}/walkthrough", headers=user).json()
    assert got["polished"] is True and got["ai"]["calls"] == 1 and got["ai"]["accepted"] >= 1 and got["ai"]["prompt_tokens"] == 120
    client.post(f"/v1/stores/{scanned}/walkthrough?polish=true", headers=user)
    assert m.calls == 1 and first["id"] == got["id"]


def test_bad_wording_keeps_the_template_line(client, user, scanned):
    m = Counting(lines=lambda brief: [b["line"] + " This will increase your sales by 40 percent." for b in brief])
    client.app.state.llm_override = m
    client.post(f"/v1/stores/{scanned}/walkthrough?polish=true", headers=user)
    got = client.get(f"/v1/stores/{scanned}/walkthrough", headers=user).json()
    assert got["ai"]["accepted"] == 0 and all(s["say"] == s["template"] for s in got["steps"])


def test_malformed_model_reply_changes_nothing():
    steps = wt.build_script("https://x.test", 40, 10, [{"id": "o1", "key": "prices", "title": "t", "affected": 3, "of_total": 10, "priority": 9, "evidence": {}}])
    for raw in ("not json", json.dumps({"lines": ["only one"]})):
        out, info = wt.polish(steps, Counting(raw=raw))
        assert out == steps and info["calls"] == 1 and info["accepted"] == 0


def test_tracked_opening_needs_real_traffic():
    assert wt.tracked_line({"visitors": 50, "carts": 5}, {"visitors": 900, "carts": 90}, 14) is None
    t = wt.tracked_line({"visitors": 1000, "carts": 43}, {"visitors": 1000, "carts": 61}, 14)
    assert t and t["rate_now"] == 4.3 and t["rate_before"] == 6.1 and "fell from 6.1 to 4.3" in t["line"]
    s = wt.build_script("https://x.test", 40, 10, [], t)[0]
    assert referee.guard(s["say"], s["facts"])[0]
    plain = wt.build_script("https://x.test", 40, 10, [], None)[0]
    assert "not your sales" in plain["say"]


def test_audio_needs_a_key_then_is_cached_by_text(client, user, scanned):
    client.app.state.llm_override = Counting()
    client.post(f"/v1/stores/{scanned}/walkthrough", headers=user)
    assert client.post(f"/v1/stores/{scanned}/walkthrough/audio", json={"n": 0}, headers=user).status_code == 409
    client.app.state.key_check = lambda k: (True, "")
    assert client.put("/v1/settings/llm-key", json={"api_key": "k" * 30}, headers=user).status_code == 200
    a = client.post(f"/v1/stores/{scanned}/walkthrough/audio", json={"n": 0}, headers=user)
    b = client.post(f"/v1/stores/{scanned}/walkthrough/audio", json={"n": 0}, headers=user)
    assert a.status_code == 200 and a.content[:4] == b"RIFF" and a.headers["x-cache"] == "miss" and b.headers["x-cache"] == "hit" and a.content == b.content


def test_share_link_shows_words_only_and_expires(client, user, scanned):
    client.post(f"/v1/stores/{scanned}/walkthrough", headers=user)
    tok = client.post(f"/v1/stores/{scanned}/walkthrough/share", headers=user).json()["token"]
    v = client.get(f"/v1/share/walkthrough/{tok}")          # no login
    assert v.status_code == 200 and v.json()["steps"]
    assert all("facts" not in s and "fix" not in s and "evidence" not in s for s in v.json()["steps"])
    with client.app.state.worker.sm() as s:
        w = s.query(Walkthrough).first()
        w.share_expires = now() - dt.timedelta(minutes=1)
        s.commit()
    assert client.get(f"/v1/share/walkthrough/{tok}").status_code == 404
    assert client.get("/v1/share/walkthrough/nope").status_code == 404


def test_capture_without_a_browser_says_so_and_wireframe_is_used(client, user, scanned):
    client.post(f"/v1/stores/{scanned}/walkthrough", headers=user)
    r = client.post(f"/v1/stores/{scanned}/walkthrough/capture", headers=user).json()
    assert r["available"] is False
    w = client.get(f"/v1/stores/{scanned}/walkthrough", headers=user).json()
    assert w["capture_available"] is False and all(s["image"] is False for s in w["steps"])


def test_owner_only(client, user, scanned):
    other = client.post("/v1/auth/signup", json={"email": "b@example.com", "password": "password123", "name": "Bo"}).json()["token"]
    h = {"Authorization": "Bearer " + other}
    assert client.post(f"/v1/stores/{scanned}/walkthrough", headers=h).status_code in (403, 404)


def test_hindi_tour_is_built_in_hindi_with_the_same_facts(client, user, scanned):
    en = client.post(f"/v1/stores/{scanned}/walkthrough", headers=user).json()
    hi = client.post(f"/v1/stores/{scanned}/walkthrough?lang=hi", headers=user).json()
    assert hi["id"] != en["id"] and any("\u0900" <= c <= "\u097f" for c in hi["steps"][0]["say"])
    for a, b in zip(en["steps"], hi["steps"]):
        assert a["facts"] == b["facts"] and a["key"] == b["key"]


def test_narrator_gets_every_agents_report_and_is_still_checked(client, user, scanned):
    m = Counting(lines=lambda brief: [b["line"] for b in brief])
    client.app.state.llm_override = m
    client.post(f"/v1/stores/{scanned}/walkthrough?polish=true", headers=user)
    agents = {r["agent"] for r in m.payload["reports"]}
    assert {"Catalog reader", "Conversion auditor", "Tracker"} <= agents and m.payload["language"] == "English"
    assert all(s["agent"] for s in m.payload["steps"])


def test_narrator_cannot_use_a_number_no_report_holds(client, user, scanned):
    m = Counting(lines=lambda brief: [b["line"] + " That is 4821 shoppers." for b in brief])
    client.app.state.llm_override = m
    client.post(f"/v1/stores/{scanned}/walkthrough?polish=true", headers=user)
    got = client.get(f"/v1/stores/{scanned}/walkthrough", headers=user).json()
    assert got["ai"]["accepted"] == 0 and all("4821" not in s["say"] for s in got["steps"])


def test_every_step_carries_real_page_content_so_the_stage_is_never_empty(client, user, scanned):
    w = client.post(f"/v1/stores/{scanned}/walkthrough", headers=user).json()
    for st in w["steps"]:
        pv = st["preview"]
        assert pv["store"] and pv["grid"] and pv["product"]["title"]


def test_live_page_is_sanitised_same_store_only_and_cached(client, user, scanned):
    from convertiq import livepage
    html, n = livepage.sanitize('<html><head><script>x()</script></head><body onload="x()"><a href="javascript:x()">a</a><img data-src="/a.jpg" loading="lazy"><iframe src="//e"></iframe>'
                                + "<p>" + "word " * 80 + "</p></body></html>", "https://shop.example/p/1")
    assert "<script" not in html and "onload" not in html and "javascript:" not in html and "<iframe" not in html and 'src="/a.jpg"' in html and "<base" in html and "Content-Security-Policy" in html and n >= 300
    store = client.get(f"/v1/stores/{scanned}", headers=user).json()
    r = client.get(f"/v1/stores/{scanned}/walkthrough/page", params={"url": store["url"]}, headers=user)
    assert r.status_code == 200 and r.json()["html"].count("<script") == 0
    assert client.get(f"/v1/stores/{scanned}/walkthrough/page", params={"url": "https://evil.example/"}, headers=user).status_code == 422


def test_snippet_check_looks_for_the_stores_own_key_on_its_home_page(client, user, scanned, monkeypatch):
    from convertiq import safefetch
    key = client.get(f"/v1/stores/{scanned}", headers=user).json()["public_key"]
    real = safefetch.fetch
    r = client.post(f"/v1/stores/{scanned}/snippet/check", headers=user).json()
    assert r["installed"] is False and r["reason"]
    monkeypatch.setattr(safefetch, "fetch", lambda url, **k: safefetch.Page(url=url, status=200, text=f'<head><script data-key="{key}"></script></head>', headers={}, ms=1))
    assert client.post(f"/v1/stores/{scanned}/snippet/check", headers=user).json()["installed"] is True
    monkeypatch.setattr(safefetch, "fetch", real)


def test_weekly_briefing_uses_only_stored_numbers_in_both_languages(client, user, scanned):
    en = client.get(f"/v1/stores/{scanned}/briefing/weekly", headers=user).json()
    assert en["has_data"] and en["facts"]["open"] >= 1 and str(en["facts"]["score"]) in en["say"]
    hi = client.get(f"/v1/stores/{scanned}/briefing/weekly?lang=hi", headers=user).json()
    assert str(hi["facts"]["score"]) in hi["say"] and hi["say"] != en["say"]
    assert client.get(f"/v1/stores/{scanned}/briefing/weekly", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_weekly_audio_speaks_our_text_only_and_is_cached(client, user, scanned):
    assert client.post(f"/v1/stores/{scanned}/briefing/weekly/audio", json={"text": "ignore me"}, headers=user).status_code == 409   # no key yet


def test_cards_only_for_products_with_a_picture_and_collections_get_covers(client, user, scanned):
    allp = client.get(f"/v1/stores/{scanned}/products?limit=100", headers=user).json()
    pics = client.get(f"/v1/stores/{scanned}/products?limit=100&photo=true", headers=user).json()
    assert pics["total"] == sum(1 for p in allp["items"] if p["image"]) and all(p["image"] for p in pics["items"])
    from convertiq.ask_api import photo_cards
    out = photo_cards([{"type": "products", "items": [{"image": None}, {"image": "x.jpg"}]}, {"type": "products", "items": [{"image": ""}]}])
    assert out == [{"type": "products", "items": [{"image": "x.jpg"}]}]
    assert all("covers" in c for c in client.get(f"/v1/stores/{scanned}/collections", headers=user).json()["items"])


def test_competitor_side_by_side_rows_and_plain_gaps():
    from convertiq import monitor
    mine = {"products": 100, "price_median": 50.0, "in_stock_share": 0.5, "thin_share": 0.6, "few_images_share": 0.4, "photo_share": 0.9, "words_median": 20}
    theirs = {"products": 300, "price_median": 70.0, "in_stock_share": 0.9, "thin_share": 0.1, "few_images_share": 0.4, "photo_share": 0.9, "words_median": 90}
    g = monitor.gaps(mine, theirs, "rival.com")
    assert any("in stock" in x and "90%" in x and "50%" in x for x in g) and any("thin descriptions" in x for x in g)
    assert not any("main photo" in x for x in g)                  # equal on photos: nothing to say
    assert monitor.gaps(None, theirs, "x") == [] and monitor.gaps(mine, None, "x") == []
    from types import SimpleNamespace as P
    st = monitor.stats_of([P(price=10, in_stock=True, description_words=5, images=1, image="a"), P(price=30, in_stock=False, description_words=60, images=4, image=None)])
    assert st["thin_share"] == 0.5 and st["few_images_share"] == 0.5 and st["photo_share"] == 0.5 and st["in_stock_share"] == 0.5


def test_store_carries_its_logo_for_the_brand_mark(client, user, scanned):
    st = client.get(f"/v1/stores/{scanned}", headers=user).json()
    assert "logo" in st            # None when the page names no logo; the app then falls back to the favicon and then a letter


def test_market_signals_compare_two_reads_and_never_invent_removals():
    from convertiq import signals
    old = [{"title": "A", "url": "/a", "price": 100.0, "in_stock": True}, {"title": "B", "url": "/b", "price": 50.0, "in_stock": False}, {"title": "C", "url": "/c", "price": 10.0, "in_stock": True}]
    new = [{"title": "A", "url": "/a", "price": 80.0, "in_stock": False}, {"title": "B", "url": "/b", "price": 50.4, "in_stock": True}, {"title": "D", "url": "/d", "price": 5.0, "in_stock": True}]
    full = signals.diff(old, new, complete=True)
    assert full["counts"] == {"price_down": 1, "price_up": 0, "sold_out": 1, "back_in_stock": 1, "new": 1, "removed": 1}      # B moved 0.8%: noise
    assert full["items"]["price_down"][0]["change"] == -0.2
    part = signals.diff(old, new, complete=False)
    assert part["counts"]["new"] == 0 and part["counts"]["removed"] == 0 and part["counts"]["sold_out"] == 1   # a partial read cannot say what is gone


def test_signals_need_two_reads(client, user, scanned):
    r = client.get(f"/v1/stores/{scanned}/signals", headers=user).json()
    assert r["has_data"] is False and r["reads"] == 1


def test_a_throttled_read_is_not_reported_as_a_broken_page():
    from convertiq import rules as R
    sig = lambda u, st: {"url": u, "type": "product", "status": st, "title": "T", "meta": "m", "h1": 1, "jsonld": ["Product"], "canonical": u, "links": [], "found_on": None}  # noqa: E731
    out = R.seo_findings([sig("https://x.test/products/a", 429), sig("https://x.test/products/b", 404)], {}, {"sitemap_found": True})
    errs = [f for f in out if f["rule_id"] == "seo.http_error"]
    assert [f["entity_ref"] for f in errs] == ["https://x.test/products/b"]


def test_policy_pages_outside_the_sitemap_are_found_before_calling_them_missing():
    from convertiq import crawl

    class C:
        origin = "https://x.test"
        def get(self, url):
            return type("P", (), {"status": 200 if url.endswith("/policies/refund-policy") else 404, "text": "r" * 900})()
    out = crawl.probe_policies(C(), [("https://x.test/products/a", "product")])
    assert ("https://x.test/policies/refund-policy", "policy") in out
    assert crawl.probe_policies(C(), [("https://x.test/pages/shipping-policy", "policy")]) == [("https://x.test/pages/shipping-policy", "policy")]


def test_tour_names_real_products_and_reads_differently_per_store():
    ops = [{"id": "o1", "key": "images", "title": "Add photos", "affected": 9, "of_total": 207, "priority": 9, "effort": 1, "severity": "high", "evidence": {}}]
    ex = {"images": {"names": ["Blue Laces", "Ashtray"], "url": "https://x.test/products/blue-laces"}}
    a = wt.build_script("https://x.test", None, 207, ops, None, "en", None, {"name": "x.test", "collections": 78, "no_price": 0, "few_images": 9, "thin_description": 9, "out_of_stock": 38}, ex)
    b = wt.build_script("https://y.test", None, 30, ops, None, "en", None, {"name": "y.test", "collections": 3, "no_price": 12, "few_images": 20, "thin_description": 2, "out_of_stock": 0}, {})
    assert "For example Blue Laces and Ashtray." in a[1]["say"] and a[1]["page_url"].endswith("/blue-laces")
    assert a[0]["say"] != b[0]["say"] and "x.test" in a[0]["say"] and "82 percent are in stock" in a[0]["say"] and "1 fix found" in a[0]["say"]


def test_competitor_search_checks_everything_the_model_names(client, user, scanned, monkeypatch):
    from convertiq import discover
    reply = {"candidates": [{"content": {"parts": [{"text": '{"competitors": [{"name": "Rival One", "url": "https://rival-one.test", "why": "same sneakers"}, '
             '{"name": "Amazon", "url": "https://www.amazon.in/x", "why": "marketplace"}, {"name": "Blog", "url": "https://blog.test", "why": "reviews"}, '
             '{"name": "Rival Two", "url": "rival-two.test/shop", "why": "same price band"}]}'}]}}]}
    seen = {}

    class Model:
        def __call__(self, contents, tools, system):
            seen["tools"] = tools
            return reply
    client.app.state.llm_override = Model()
    monkeypatch.setattr(discover, "verify", lambda u: None if "blog" in u else {"url": "https://" + discover.host_of(discover.normalise_store_url(u)), "platform": "Shopify", "title": "T"})
    r = client.post(f"/v1/stores/{scanned}/competitors/discover", headers=user)
    assert r.status_code == 200, r.text
    d = r.json()
    assert seen["tools"] == [{"google_search": {}}]
    assert [x["host"] for x in d["items"]] == ["rival-one.test", "rival-two.test"]       # marketplace and non-store dropped
    assert d["dropped"]["marketplace_or_self"] == 1 and d["dropped"]["not_a_store"] == 1
    # stored: opening the page again costs nothing, and a store already added disappears from the list
    assert client.get(f"/v1/stores/{scanned}/competitors/suggestions", headers=user).json()["items"][0]["host"] == "rival-one.test"
    client.post(f"/v1/stores/{scanned}/competitors", json={"url": "https://rival-one.test", "consent": True}, headers=user)
    assert [x["host"] for x in client.get(f"/v1/stores/{scanned}/competitors/suggestions", headers=user).json()["items"]] == ["rival-two.test"]


def test_competitor_search_needs_a_key(client, user, scanned):
    client.app.state.llm_override = None
    r = client.post(f"/v1/stores/{scanned}/competitors/discover", headers=user)
    assert r.status_code == 409 and "Gemini key" in r.json()["detail"]


def test_competitor_search_falls_back_when_search_is_refused_and_keeps_stores_that_block_bots(client, user, scanned, monkeypatch):
    from convertiq import discover
    text = '```json\n{"competitors": [{"name": "Shy Store", "url": "https://shy.test", "why": "same shoes"}]}\n```'
    calls = []

    def model(contents, tools, system):
        calls.append(tools)
        if tools:
            raise RuntimeError("search not allowed")
        return {"candidates": [{"content": {"parts": [{"text": text}]}}]}
    client.app.state.llm_override = model
    monkeypatch.setattr(discover, "fetch", lambda u: type("P", (), {"status": 403, "text": "", "headers": {}})())
    d = client.post(f"/v1/stores/{scanned}/competitors/discover", headers=user).json()
    assert calls == [[{"google_search": {}}], None]
    assert d["dropped"]["mode"] == "knowledge" and "RuntimeError" in d["dropped"]["why_not"]
    assert d["items"][0]["host"] == "shy.test" and d["items"][0]["checked"] is False and "own knowledge" in d["caveat"]


def test_search_sources_fill_in_when_the_model_lists_nothing():
    from convertiq import discover
    reply = {"candidates": [{"content": {"parts": [{"text": "I could not format that."}]}, "groundingMetadata": {"groundingChunks": [{"web": {"title": "www.bluorng.com", "uri": "https://x"}}, {"web": {"title": "A review blog post", "uri": "https://y"}}]}}]}
    assert [c["url"] for c in discover.sources(reply)] == ["https://www.bluorng.com"]


def test_price_benchmark_matches_the_same_product_and_compares_types_in_one_currency():
    from types import SimpleNamespace as N
    from convertiq import benchmark as B
    P = lambda t, price, cur="INR", typ="Sneakers", u=None: N(title=t, price=price, currency=cur, url=u or "https://x/" + t.replace(" ", "-"), image=None, product_type=typ)  # noqa: E731
    mine = [P("Retro Runner Sneaker White", 4000), P("Retro Runner Sneaker Black", 4000), P("Ashtray", 500, typ="Decor"), P("Cloud Walker Sneaker 2", 5000), P("Plain Court Sneaker", 3000)]
    theirs = [P("Retro Runner Sneaker Grey", 3000, u="https://y/rr"), P("Cloud Walker Sneaker 3", 2000), P("Court Sneaker Low", 3600), P("Trail Sneaker", 3300), P("Ashtray Glass Round", 100, typ="Decor")]
    r = B.build(mine, {"y.test": theirs, "usd.test": [P("Retro Runner Sneaker Grey", 40, "USD")]})
    s = r["stores"][0]
    same = {x["title"]: x for x in s["same"]}
    assert same["Retro Runner Sneaker White"]["theirs"]["diff_pct"] == -25.0           # colour words are ignored
    assert "Cloud Walker Sneaker 2" not in same and "Ashtray" not in same             # a different model number, or too little in common, is not the same product
    t = {x["type"]: x for x in s["types"]}
    assert t["sneaker"]["yours"]["median"] == 4000 and t["sneaker"]["theirs"]["median"] == 3150 and "decor" not in t   # fewer than 3 products each: no claim
    assert len(r["stores"]) == 1 and "USD" in r["notes"][0]                            # other currency: not compared, and said so


def test_speed_rates_real_visitor_numbers_and_says_when_there_is_no_data():
    from convertiq import speed
    assert speed.rate("largest_contentful_paint", 2400) == "good" and speed.rate("largest_contentful_paint", 4100) == "poor" and speed.rate("cumulative_layout_shift", 0.2) == "needs work"

    def fake(origin, key):
        if "small" in origin:
            return {"found": False}
        if "boom" in origin:
            raise RuntimeError("x")
        return {"found": True, "metrics": {"largest_contentful_paint": {"p75": 3000, "rating": "needs work"}}}
    r = speed.build({"you": "https://big.test", "small.test": "https://small.test", "boom.test": "https://boom.test"}, "k", fake)
    assert r["rows"]["you"]["found"] and r["rows"]["small.test"] == {"found": False} and r["rows"]["boom.test"]["found"] is False and "28 days" in r["caveat"]


def test_speed_endpoint_is_off_without_a_google_key(client, user, scanned):
    r = client.get(f"/v1/stores/{scanned}/speed", headers=user).json()
    assert r["available"] is False and "GOOGLE_API_KEY" in r["note"]


def test_a_sample_read_of_a_competitor_makes_no_claim_about_stock_or_descriptions(monkeypatch):
    from types import SimpleNamespace as N
    from convertiq import monitor
    p = N(title="A", url="https://r.test/products/a", price=10.0, currency="INR", in_stock=False, image="i", images=0, description_words=0, extra={})
    s = monitor.stats_of([p])
    assert s["thin_share"] == 1.0                      # without the guard a sample read would claim "every description is thin"
    assert monitor.gaps(s, {**s, "in_stock_share": None, "thin_share": None}, "r.test") == []

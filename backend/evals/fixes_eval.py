"""Fix generation and verification against a planted store that changes over time (before, after the owner's edits, after a revert)."""
from __future__ import annotations

import html as H
import json
import re
from typing import Any

from convertiq import fixes as F, verify as V
import os

for _k, _v in {"DATABASE_URL": "sqlite:///:memory:", "CONVERTIQ_ALLOW_PRIVATE_FETCH": "1", "CONVERTIQ_WORKER": "inline", "CONVERTIQ_CRAWL_DELAY": "0"}.items():
    os.environ.setdefault(_k, _v)

from . import planted  # noqa: E402


class Store:
    """The planted store plus the edits an owner makes by hand. ConvertIQ only ever reads it."""
    def __init__(self) -> None:
        self.edits: dict[tuple[int, str], str] = {}

    def handler(self, path: str, q: dict, origin: str):
        code, ctype, body, hdr = planted.handler(path, q, origin)
        m = re.match(r"/products/item-(\d+)$", path)
        if not m or code != 200:
            return code, ctype, body, hdr
        i = int(m.group(1))
        for (n, kind), text in self.edits.items():
            if n != i:
                continue
            if kind == "page_title":
                body = re.sub(r"<title>.*?</title>", "", body)
                body = body.replace("<head>", f"<head><title>{H.escape(text)}</title>", 1)
            elif kind == "meta_description":
                body = re.sub(r"<meta name=description[^>]*>", "", body)
                body = body.replace("<head>", f'<head><meta name="description" content="{H.escape(text, quote=True)}">', 1)
            elif kind == "h1":
                body = re.sub(r"<h1>.*?</h1>", "", body)
                body = body.replace("<body>", f"<body><h1>{H.escape(text)}</h1>", 1)
            elif kind == "canonical":
                body = re.sub(r'<link rel="canonical"[^>]*>', "", body)
                body = body.replace("<head>", f'<head><link rel="canonical" href="{text}">', 1)
            elif kind == "structured_data":
                body = re.sub(r'<script type="application/ld\\+json">.*?</script>', "", body, flags=re.S)
                body = body.replace("<head>", "<head>" + text, 1)
            elif kind == "product_description":
                body = body.replace("<body>", f"<body><div class=desc>{H.escape(text)}</div>", 1)
        return code, ctype, body, hdr


def product(i: int, origin: str) -> dict[str, Any]:
    j = planted.product_json(i)
    price = float(j["variants"][0]["price"])
    return dict(title=j["title"], vendor=j["vendor"] or None, product_type=j["product_type"] or None, price=price, currency="USD", url=f"{origin}/products/{j['handle']}", image=None, in_stock=True)


def generation_checks(origin: str) -> list[dict[str, Any]]:
    rows = []
    def add(name: str, ok: bool, detail: str = "") -> None:
        rows.append({"name": name, "ok": bool(ok), "detail": detail})
    for i in (0, 6, 12, 15):
        p = product(i, origin)
        t = F.gen_title(p["title"], p["vendor"], "Plant Shop")
        add(f"title for item-{i} is 10 to 70 characters", 10 <= len(t) <= 70, f"{len(t)}: {t}")
    for i in (1, 6, 15):
        p = product(i, origin)
        m = F.gen_meta(p["title"], p["vendor"], p["price"], p["currency"], "shop.test")
        add(f"meta for item-{i} is 50 to 170 characters", 50 <= len(m) <= 170, f"{len(m)}")
    p = product(7, origin)
    ld = F.gen_jsonld(p)
    data = json.loads(re.search(r">(.*)</script>", ld, re.S).group(1))
    add("structured data parses and carries the real price", data["@type"] == "Product" and float(data["offers"]["price"]) == p["price"] and data["offers"]["priceCurrency"] == "USD", ld[:80])
    add("canonical drops tracking parameters", F.self_url(p["url"] + "?utm_source=x#top") == p["url"])
    p = product(15, origin)
    good = "Classic Cotton Tee 15 by Acme is a tee made for everyday wear. It pairs easily with jeans or shorts and suits warm days and relaxed weekends alike, with a simple cut that works for most wardrobes."
    add("a clean description is accepted", not F.check_description(good, p), "; ".join(F.check_description(good, p)))
    for name, text in [("invented number", good + " Contains 85 percent organic cotton."), ("unbacked claim", good + " The best tee, guaranteed."), ("html", good + " <b>Buy</b>"), ("too short", "A tee."),
                       ("off topic", "This garment is made for everyday wear and pairs easily with jeans or shorts, suiting warm days and relaxed weekends alike, with a simple cut that works for most wardrobes and travel.")]:
        add(f"description with {name} is rejected", bool(F.check_description(text, p)))
    return rows


def run() -> dict[str, Any]:
    from fastapi.testclient import TestClient
    from convertiq.api import create_app
    from .catalog_fixtures import serve_dynamic

    rows: list[dict[str, Any]] = []
    def add(name: str, ok: bool, detail: str = "") -> None:
        rows.append({"name": name, "ok": bool(ok), "detail": detail})

    store = Store()
    url, stop = serve_dynamic(store.handler)
    try:
        for r in generation_checks(url):
            rows.append(r)
        c = TestClient(create_app())
        tok = c.post("/v1/auth/signup", json={"email": "e@example.com", "password": "password123", "name": "E"}).json()["token"]
        h = {"Authorization": "Bearer " + tok}
        sid = c.post("/v1/stores", json={"url": url}, headers=h).json()["id"]
        c.post(f"/v1/stores/{sid}/crawl", headers=h)
        gen = c.post(f"/v1/stores/{sid}/fixes/generate", json={"limit": 50}, headers=h).json()
        by = {(f["kind"], f["entity_ref"].rsplit("-", 1)[1]): f for f in gen["items"]}
        add("drafts are created for the planted defects", all(k in by for k in [("page_title", "0"), ("meta_description", "1"), ("h1", "2"), ("canonical", "4"), ("structured_data", "7")]), f"{gen['created']} drafts")
        add("descriptions wait for the AI and say so", by.get(("product_description", "0"), {}).get("status") == "needs_ai")
        add("nothing is applied or approved by ConvertIQ itself", all(f["status"] in ("draft", "needs_ai") for f in gen["items"]))
        add("a draft cannot be marked applied before approval", c.post(f"/v1/stores/{sid}/fixes/{by[('page_title', '0')]['id']}/status", json={"status": "applied"}, headers=h).status_code == 409)
        add("a draft cannot be verified before it is applied", c.post(f"/v1/stores/{sid}/fixes/{by[('page_title', '0')]['id']}/verify", headers=h).status_code == 409)

        def go(kind: str, n: str, apply_text: str | None, expect: str, label: str, edit_to: str | None = None) -> None:
            f = by[(kind, n)]
            if edit_to:
                c.post(f"/v1/stores/{sid}/fixes/{f['id']}/edit", json={"text": edit_to}, headers=h)
            c.post(f"/v1/stores/{sid}/fixes/{f['id']}/status", json={"status": "approved"}, headers=h)
            c.post(f"/v1/stores/{sid}/fixes/{f['id']}/status", json={"status": "applied"}, headers=h)
            if apply_text is not None:
                store.edits[(int(n), kind)] = apply_text
            r = c.post(f"/v1/stores/{sid}/fixes/{f['id']}/verify", headers=h).json()
            add(label, r["result"] == expect, f"expected {expect}, got {r['result']}")

        t0 = by[("page_title", "0")]["proposed"]["text"]
        go("page_title", "0", t0, "verified", "owner applies the title: verified")
        go("meta_description", "1", by[("meta_description", "1")]["proposed"]["text"], "verified", "owner applies the meta description: verified")
        go("h1", "2", by[("h1", "2")]["proposed"]["text"], "verified", "owner applies the heading: verified")
        go("canonical", "4", by[("canonical", "4")]["proposed"]["text"], "verified", "owner applies the canonical: verified")
        go("structured_data", "7", by[("structured_data", "7")]["proposed"]["text"], "verified", "owner pastes the structured data: verified")
        go("page_title", "12", None, "not_found", "marked applied but the store never changed: not_found")
        # regression: the owner's theme update drops the title again
        f = by[("page_title", "0")]
        del store.edits[(0, "page_title")]
        r = c.post(f"/v1/stores/{sid}/fixes/{f['id']}/verify", headers=h).json()
        add("the change is later lost: regressed", r["result"] == "regressed", r["result"])
        hist = {x["id"]: x for x in c.get(f"/v1/stores/{sid}/fixes", headers=h).json()["items"]}[f["id"]]["verifications"]
        add("history shows verified then regressed", [v["result"] for v in hist] == ["verified", "regressed"], str([v["result"] for v in hist]))
        # unreachable page: nothing concluded
        from convertiq.db import Fix
        sm = c.app.state.worker.sm
        with sm() as s:
            s.add(Fix(id="fx_missing", store_id=sid, kind="page_title", entity_ref=f"{url}/products/item-9", rule_id="seo.missing_title", current={}, proposed={"text": "x" * 20}, status="applied", source="rules"))
            s.commit()
        r = c.post(f"/v1/stores/{sid}/fixes/fx_missing/verify", headers=h).json()
        add("a page that errors gives unreachable and no conclusion", r["result"] == "unreachable", r["result"])
        add("a page on another domain is never fetched", V.verify_fix(sm, _foreign(sm, sid))["result"] == "unreachable")
        csvr = c.get(f"/v1/stores/{sid}/fixes/export.csv", headers=h)
        add("approved fixes export as CSV", csvr.status_code == 200 and csvr.text.startswith("page,field,current,new_value"), csvr.text[:40])
    finally:
        stop()
    return {"scenarios": len(rows), "passed": sum(r["ok"] for r in rows), "pass_rate": sum(r["ok"] for r in rows) / len(rows), "rows": rows}


def _foreign(sm, sid: str) -> str:
    from convertiq.db import Fix
    with sm() as s:
        s.add(Fix(id="fx_foreign", store_id=sid, kind="page_title", entity_ref="http://127.0.0.1:1/other", rule_id="seo.missing_title", current={}, proposed={"text": "y" * 20}, status="applied", source="rules"))
        s.commit()
    return "fx_foreign"

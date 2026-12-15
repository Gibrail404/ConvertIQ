"""Verification engine: after a person applies a fix, read the one page again and check the change is really there.

Results: verified (the change is live), not_found (the page is reachable but the change is not there), regressed (it was verified before and is gone now),
unreachable (the page could not be read: nothing is concluded). Each result stores evidence and a diff against the previous read of that page.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from . import analysis, fixes as F
from .crawl import Crawler
from sqlalchemy import select

from .db import Fix, Store, Verification, now


def norm(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "")).strip().lower()


def check_page(kind: str, proposed: dict[str, Any], sig: dict[str, Any], html: str, url: str) -> tuple[bool, dict[str, Any]]:
    """Pure check: does this fetched page contain the change? Returns (present, evidence)."""
    text = proposed.get("text", "")
    if kind == "page_title":
        return norm(sig["title"]) == norm(text), {"found": sig["title"], "expected": text}
    if kind == "meta_description":
        return norm(sig["meta"]) == norm(text), {"found": sig["meta"], "expected": text}
    if kind == "h1":
        return sig["h1"] == 1, {"h1_count": sig["h1"], "expected": 1}
    if kind == "canonical":
        want = F.self_url(url)
        have = sig["canonical"]
        return F.self_url(have) == want if have else False, {"found": have, "expected": want}
    if kind == "structured_data":
        ok = "Product" in (sig["jsonld"] or [])
        return ok, {"types": sig["jsonld"], "price_in_markup": sig["jsonld_price"]}
    if kind == "product_description":
        body = norm(BeautifulSoup(html, "lxml").get_text(" ", strip=True))
        head = " ".join(norm(text).split()[:8])
        return bool(head) and head in body, {"expected_start": head, "page_words": len(body.split())}
    return False, {"error": "unknown kind"}


def verify_fix(sm, fix_id: str, delay: float = 0.25, fetcher=None) -> dict[str, Any]:
    with sm() as s:
        fx = s.get(Fix, fix_id)
        st = s.get(Store, fx.store_id)
        origin = st.url.rstrip("/")
        kind, url, proposed = fx.kind, fx.entity_ref, dict(fx.proposed)
        prev = s.scalars(select(Verification).where(Verification.fix_id == fix_id).order_by(Verification.id.desc())).first()
        was_verified = fx.status == "verified" or bool(prev and prev.result == "verified")
        if urlparse(url).netloc.removeprefix("www.") != urlparse(origin).netloc.removeprefix("www."):
            return {"result": "unreachable", "evidence": {"error": "page is not on this store's domain"}}
    c = Crawler(origin, delay=delay, budget=30)
    c.load_robots()
    pg = (fetcher or c.get)(url)
    if pg is None or pg.status >= 400:
        result, ev = "unreachable", {"status": getattr(pg, "status", None), "note": "The page could not be read (blocked by robots.txt, an error, or no answer). Nothing is concluded."}
    else:
        sig = analysis.parse_signal(url, "product", pg, urlparse(origin).netloc)
        present, ev = check_page(kind, proposed, sig, pg.text, url)
        ev["content_hash"] = sig["content_hash"]
        result = "verified" if present else ("regressed" if was_verified else "not_found")
        if prev and prev.evidence.get("content_hash"):
            ev["page_changed_since_last_read"] = prev.evidence["content_hash"] != sig["content_hash"]
            if prev.evidence.get("found") is not None and prev.evidence.get("found") != ev.get("found"):
                ev["diff"] = {"before": prev.evidence.get("found"), "after": ev.get("found")}
    with sm() as s:
        fx = s.get(Fix, fix_id)
        s.add(Verification(store_id=fx.store_id, fix_id=fix_id, result=result, evidence=ev))
        if result == "verified":
            fx.status, fx.verified_at = "verified", now()
        elif result in ("not_found", "regressed"):
            fx.status = "failed"
        fx.updated = now()
        s.commit()
    return {"result": result, "evidence": ev}

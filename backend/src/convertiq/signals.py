"""Market signals: what changed on the public site between two reads.

These are observed facts (a price moved, an item sold out, a product appeared), not traffic or sales. Built from stored reads only, no new fetch and no model call.
"""
from __future__ import annotations

import statistics
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import CrawlRun, StoreProduct

LIMIT = 8                  # examples per kind
MIN_MOVE = 0.01            # a price move under 1% is noise


def _row(p: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"title": p["title"], "url": p["url"], "image": p.get("image"), "currency": p.get("currency"), **extra}


def diff(old: list[dict[str, Any]], new: list[dict[str, Any]], complete: bool) -> dict[str, Any]:
    """Compare two reads. New and removed products are reported only when both reads were complete, since a read that stopped at its time limit simply saw fewer products."""
    a, b = {p["url"]: p for p in old}, {p["url"]: p for p in new}
    out: dict[str, list[dict[str, Any]]] = {"price_down": [], "price_up": [], "sold_out": [], "back_in_stock": [], "new": [], "removed": []}
    for url, n in b.items():
        o = a.get(url)
        if o is None:
            if complete:
                out["new"].append(_row(n, price=n.get("price")))
            continue
        if o.get("price") and n.get("price") and abs(n["price"] - o["price"]) / o["price"] >= MIN_MOVE:
            out["price_down" if n["price"] < o["price"] else "price_up"].append(_row(n, was=o["price"], now=n["price"], change=round((n["price"] - o["price"]) / o["price"], 3)))
        if o.get("in_stock") is True and n.get("in_stock") is False:
            out["sold_out"].append(_row(n, price=n.get("price")))
        elif o.get("in_stock") is False and n.get("in_stock") is True:
            out["back_in_stock"].append(_row(n, price=n.get("price")))
    if complete:
        out["removed"] = [_row(p) for u, p in a.items() if u not in b]
    counts = {k: len(v) for k, v in out.items()}
    return {"counts": counts, "items": {k: sorted(v, key=lambda r: -abs(r.get("change", 0)))[:LIMIT] for k, v in out.items()}, "compared": len(set(a) & set(b)), "complete": complete}


def _snap(s: Session, run: CrawlRun) -> list[dict[str, Any]]:
    return [{"title": p.title, "url": p.url, "price": p.price, "currency": p.currency, "in_stock": p.in_stock, "image": p.image}
            for p in s.scalars(select(StoreProduct).where(StoreProduct.run_id == run.id))]


def _point(s: Session, run: CrawlRun) -> dict[str, Any]:
    rows = _snap(s, run)
    prices = [r["price"] for r in rows if r["price"]]
    known = [r for r in rows if r["in_stock"] is not None]
    return {"at": run.created.isoformat(), "products": len(rows), "price_median": round(statistics.median(prices), 2) if prices else None,
            "in_stock_share": round(sum(1 for r in known if r["in_stock"]) / len(known), 3) if known else None}


def build(s: Session, store_id: str) -> dict[str, Any]:
    runs = list(s.scalars(select(CrawlRun).where(CrawlRun.store_id == store_id, CrawlRun.status.in_(["done", "partial"])).order_by(CrawlRun.created.desc()).limit(10)))
    trend = [_point(s, r) for r in reversed(runs)]
    if len(runs) < 2:
        return {"has_data": False, "reads": len(runs), "trend": trend}
    cur, prev = runs[0], runs[1]
    complete = all(r.status == "done" and not (r.stats or {}).get("budget_hit") for r in (cur, prev))
    d = diff(_snap(s, prev), _snap(s, cur), complete)
    return {"has_data": True, "reads": len(runs), "since": prev.created.isoformat(), "until": cur.created.isoformat(), **d, "trend": trend}

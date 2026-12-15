"""Collection analysis and layout preview. Built only on what the public catalog shows (price, availability, brand, membership): no sales data."""
from __future__ import annotations

import statistics
from collections import defaultdict
from typing import Any

from . import rules as R

BIG = 24


def collection_metrics(collections: list[dict[str, Any]], edges: list[tuple[str, str]], products: dict[str, dict[str, Any]], features: dict[str, dict[str, bool]]) -> list[dict[str, Any]]:
    members: dict[str, list[str]] = defaultdict(list)
    for h, u in edges:
        members[h].append(u)
    out = []
    for c in collections:
        urls = [u for u in members.get(c["handle"], []) if u in products]
        ps = [products[u] for u in urls]
        prices = [p["price"] for p in ps if p.get("price") and p["price"] > 0]
        stock = [p["in_stock"] for p in ps if p.get("in_stock") is not None]
        vendors = [p["vendor"] for p in ps if p.get("vendor")]
        top = max(((v, vendors.count(v)) for v in set(vendors)), key=lambda x: x[1], default=("", 0))
        out.append({"handle": c["handle"], "title": c["title"], "url": c.get("url", ""), "declared": c.get("declared_count"), "read": len(urls),
                    "price_min": min(prices) if prices else None, "price_median": statistics.median(prices) if prices else None, "price_max": max(prices) if prices else None,
                    "sold_out_share": (sum(1 for x in stock if not x) / len(stock)) if stock else None,
                    "top_vendor": top[0] or None, "top_vendor_share": (top[1] / len(vendors)) if vendors else None, "vendors": len(set(vendors)),
                    "filters": (features.get(c.get("url", "")) or {}).get("filters"), "sort": (features.get(c.get("url", "")) or {}).get("sort")})
    return out


def collection_findings(metrics: list[dict[str, Any]], placements: dict[str, int], membership_complete: bool) -> list[dict[str, Any]]:
    out = []
    for m in metrics:
        ref = m["handle"]
        size = m["declared"] if m["declared"] is not None else m["read"]
        if m["declared"] == 0:
            out.append(R._f("merch.empty_collection", ref, declared=0))
            continue
        if size is not None and 0 < size < 5:
            out.append(R._f("merch.thin_collection", ref, products=size))
        if m["read"] >= 5 and m["sold_out_share"] is not None and m["sold_out_share"] > 0.5:
            out.append(R._f("merch.mostly_sold_out", ref, sold_out_share=round(m["sold_out_share"], 2), sampled=m["read"]))
        if m["read"] >= 10 and m["top_vendor_share"] is not None and m["top_vendor_share"] > 0.8:
            out.append(R._f("merch.vendor_dominance", ref, brand=m["top_vendor"], share=round(m["top_vendor_share"], 2)))
        if m["read"] >= 10 and m["price_min"] and m["price_max"] and m["price_max"] / m["price_min"] > 30:
            out.append(R._f("merch.price_spread_wide", ref, cheapest=m["price_min"], priciest=m["price_max"]))
        if size is not None and size > BIG and m["filters"] is False:
            out.append(R._f("merch.no_filters", ref, products=size))
        if size is not None and size > BIG and m["sort"] is False:
            out.append(R._f("merch.no_sort", ref, products=size))
    for u, n in placements.items():
        if n > 6:
            out.append(R._f("merch.over_placed", u, collections=n))
    return out


OBJECTIVES = {
    "availability_first": "In-stock products first, then by price, low to high",
    "price_low_high": "Price, low to high",
    "price_high_low": "Price, high to low",
    "variety": "Mix brands so no brand repeats back to back",
}


def preview_order(products: list[dict[str, Any]], objective: str) -> dict[str, Any]:
    """A layout suggestion from catalog data only. `products` come in the store's current order; the result says where each would move."""
    if objective not in OBJECTIVES:
        raise ValueError("unknown objective")
    cur = list(products)
    big = float("inf")
    price = lambda p: p["price"] if p.get("price") else big
    if objective == "availability_first":
        new = sorted(cur, key=lambda p: (p.get("in_stock") is False, price(p)))
    elif objective == "price_low_high":
        new = sorted(cur, key=price)
    elif objective == "price_high_low":
        new = sorted(cur, key=lambda p: (p.get("price") is None, -(p.get("price") or 0)))
    else:
        by: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for p in cur:
            by[p.get("vendor") or ""].append(p)
        queues = sorted(by.values(), key=len, reverse=True)
        new, last = [], None
        while any(queues):
            queues.sort(key=lambda q: (-len(q), q[0]["url"] if q else ""))
            pick = next((q for q in queues if q and (q[0].get("vendor") or "") != last), next((q for q in queues if q), None))
            p = pick.pop(0)
            new.append(p)
            last = p.get("vendor") or ""
    pos = {p["url"]: i for i, p in enumerate(cur)}
    moved = sum(1 for i, p in enumerate(new) if pos[p["url"]] != i)
    return {"objective": objective, "description": OBJECTIVES[objective], "moved": moved, "total": len(cur),
            "before": [p["url"] for p in cur], "after": [p["url"] for p in new],
            "label": "Layout suggestion from catalog data (price, availability, brand). It is not a prediction of sales: ConvertIQ has no sales data for this collection."}

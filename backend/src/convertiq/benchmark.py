"""Price benchmark against the stores you compare with. Public prices only; nothing here says anything about sales.

Two honest views:
  * the SAME product: a product of yours and one of theirs whose names match closely (colour and size words ignored), with the price gap;
  * by product TYPE: the median price of the types both stores sell (at least 3 products each), so "you are 40% above them on sneakers" can be checked.
Prices are compared only when both stores quote the same currency. Names that merely look alike can be different products, so every row links to both pages.
"""
from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from typing import Any

from . import similarity as sim

SAME_THRESHOLD = 0.75        # share of identical meaningful words in the two names
MIN_PER_TYPE = 3
MAX_SAME = 12
MAX_TYPES = 10


def norm_type(t: str | None) -> str:
    w = re.sub(r"[^a-z0-9 ]+", " ", (t or "").lower()).split()
    return " ".join(sim._stem(x) for x in w)


def currency_of(rows: list[Any]) -> str | None:
    c = Counter(r.currency for r in rows if getattr(r, "currency", None))
    return c.most_common(1)[0][0] if c else None


def _items(rows: list[Any]) -> list[tuple[Any, sim.Item]]:
    return [(r, sim.make_item(r.url, r.title, r.price)) for r in rows if r.price and r.title]


def same_products(mine: list[Any], theirs: list[Any]) -> list[dict[str, Any]]:
    """Best match of each of your products in one other store, by name. Candidates are found through shared words, so it stays fast on big catalogs."""
    mi, ti = _items(mine), _items(theirs)
    post: dict[str, list[int]] = defaultdict(list)
    for j, (_, it) in enumerate(ti):
        for w in it.core:
            post[w].append(j)
    out = []
    for r, it in mi:
        if len(it.core) < 2:
            continue
        votes: Counter[int] = Counter()
        for w in it.core:
            for j in post.get(w, [])[:sim.MAX_POSTING_SCAN]:
                votes[j] += 1
        best, score = None, 0.0
        for j, v in votes.most_common(8):
            if v < 2:
                break
            o = ti[j][1]
            if it.numeric != o.numeric:            # a model number that differs is a different product
                continue
            s = sim.jaccard(it.core, o.core)
            if s > score:
                best, score = j, s
        if best is not None and score >= SAME_THRESHOLD:
            t = ti[best][0]
            out.append({"title": r.title, "yours": {"price": r.price, "url": r.url, "image": getattr(r, "image", None)},
                        "theirs": {"title": t.title, "price": t.price, "url": t.url, "image": getattr(t, "image", None), "diff_pct": round(100 * (t.price - r.price) / r.price, 1)}, "match": round(score, 2)})
    return out


def by_type(mine: list[Any], theirs: list[Any]) -> list[dict[str, Any]]:
    a, b = defaultdict(list), defaultdict(list)
    for r in mine:
        if r.price and norm_type(r.product_type):
            a[norm_type(r.product_type)].append(r.price)
    for r in theirs:
        if r.price and norm_type(getattr(r, "product_type", None)):
            b[norm_type(r.product_type)].append(r.price)
    rows = []
    for k in a.keys() & b.keys():
        if len(a[k]) >= MIN_PER_TYPE and len(b[k]) >= MIN_PER_TYPE:
            ym, tm = statistics.median(a[k]), statistics.median(b[k])
            rows.append({"type": k, "yours": {"n": len(a[k]), "median": round(ym, 2)}, "theirs": {"n": len(b[k]), "median": round(tm, 2)}, "diff_pct": round(100 * (tm - ym) / ym, 1) if ym else None})
    return sorted(rows, key=lambda r: -(r["yours"]["n"] + r["theirs"]["n"]))[:MAX_TYPES]


def build(mine: list[Any], comps: dict[str, list[Any]]) -> dict[str, Any]:
    """comps: competitor host -> its product rows. Returns what can be said, and why anything was left out."""
    my_cur = currency_of(mine)
    stores, notes = [], []
    for host, rows in comps.items():
        cur = currency_of(rows)
        if not rows:
            notes.append(f"{host}: no products read yet.")
            continue
        if my_cur and cur and cur != my_cur:
            notes.append(f"{host} quotes prices in {cur}, you quote {my_cur}, so prices are not compared.")
            continue
        sp = same_products(mine, rows)
        stores.append({"host": host, "currency": cur, "products": len(rows), "same": sorted(sp, key=lambda x: -abs(x["theirs"]["diff_pct"]))[:MAX_SAME], "same_total": len(sp), "types": by_type(mine, rows)})
    return {"currency": my_cur, "stores": stores, "notes": notes, "yours_n": len(mine),
            "caveat": "Public prices as listed, same currency only. Two products with similar names can still differ in quality or materials, so open both pages before you act. This says nothing about sales."}

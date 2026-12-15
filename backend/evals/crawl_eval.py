"""Score the crawler against planted catalogs: did it read every product, price, stock flag and collection membership correctly?"""
from __future__ import annotations

import os
from typing import Any

os.environ.setdefault("CONVERTIQ_ALLOW_PRIVATE_FETCH", "1")

from sqlalchemy import select

from convertiq import crawl, queue as q
from convertiq.db import CrawlRun, Store, StoreCollection, StoreEdge, StorePage, StoreProduct, User, make_engine, make_sessionmaker, new_id

from .catalog_fixtures import Truth, serve_dynamic, shopify_like, woo_like


def make_db():
    sm = make_sessionmaker(make_engine("sqlite:///:memory:"))
    with sm() as s:
        s.add(User(id="u1", email="e@x.test", pw_hash="x"))
        s.commit()
    return sm


def run_one(sm, url: str, **opts: Any) -> str:
    """Create a store and a run, queue the crawl job and let a worker run it. Returns the run id."""
    with sm() as s:
        st = Store(id=new_id("st"), user_id="u1", url=url, host=url.split("//")[1], public_key=new_id("pk"))
        s.add(st); s.flush()
        run = CrawlRun(id=new_id("cr"), store_id=st.id)
        s.add(run); s.commit()
        rid = run.id
        q.enqueue(s, "crawl", {"run_id": rid, "delay": 0.0, **opts}, key=f"crawl:{rid}", max_attempts=2)
    q.Worker(sm, {"crawl": crawl.run_crawl}).drain()
    return rid


def score(sm, rid: str, truth: Truth) -> dict[str, Any]:
    with sm() as s:
        run = s.get(CrawlRun, rid)
        prods = {p.handle: p for p in s.scalars(select(StoreProduct).where(StoreProduct.run_id == rid))}
        cols = {c.handle: c for c in s.scalars(select(StoreCollection).where(StoreCollection.run_id == rid))}
        edges = {(e.src, e.dst.rstrip("/").rsplit("/", 1)[-1]) for e in s.scalars(select(StoreEdge).where(StoreEdge.run_id == rid))}
        pages = {}
        for p in s.scalars(select(StorePage).where(StorePage.run_id == rid)):
            pages[p.type] = pages.get(p.type, 0) + 1
        stats, status = run.stats, run.status
    want = {p["handle"]: p for p in truth.products}
    found = [h for h in want if h in prods]
    price_ok = sum(1 for h in found if prods[h].price is not None and abs(prods[h].price - float(want[h]["price"])) < 0.005)
    stock_ok = sum(1 for h in found if prods[h].in_stock == want[h]["available"])
    true_edges = {(c, h) for c, members in truth.collections.items() for h in members}
    tp = len(edges & true_edges)
    return {"status": status, "products_found": len(found), "products_expected": len(want), "product_recall": len(found) / len(want), "extra_products": len(prods) - len(found),
            "price_accuracy": price_ok / max(1, len(found)), "stock_accuracy": stock_ok / max(1, len(found)),
            "collections_found": len(set(cols) & set(truth.collections)), "collections_expected": len(truth.collections),
            "membership_precision": tp / max(1, len(edges)), "membership_recall": tp / len(true_edges), "pages": pages, "requests": stats.get("requests")}


def run() -> dict[str, Any]:
    out: dict[str, Any] = {}
    truth = Truth(600, 6)
    for name, handler in (("shopify-like (600 products, 7 collections)", shopify_like(truth)), ("woocommerce-like (600 products, 7 categories)", woo_like(truth))):
        url, stop = serve_dynamic(handler)
        try:
            sm = make_db()
            out[name] = score(sm, run_one(sm, url), truth)
        finally:
            stop()
    return out

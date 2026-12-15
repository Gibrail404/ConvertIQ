"""Read signals from fetched pages, run the rules on a finished crawl, and save findings plus score snapshots."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any
from urllib.parse import urldefrag, urljoin, urlparse

from bs4 import BeautifulSoup
from sqlalchemy import delete, select

from . import rules as R
from . import merch, opportunities as opp_mod, similarity
from .db import Audit, ClusterDismissal, Opportunity, new_id, CrawlRun, Finding, PageSignal, ProductCluster, ScoreSnapshot, StoreCollection, StoreEdge, StorePage, StoreProduct, now
from .safefetch import Page


def _ld_types_and_price(soup: BeautifulSoup) -> tuple[list[str], float | None]:
    types: list[str] = []
    price: float | None = None

    def walk(x: Any) -> None:
        nonlocal price
        if isinstance(x, list):
            for i in x:
                walk(i)
        elif isinstance(x, dict):
            t = x.get("@type")
            for tt in (t if isinstance(t, list) else [t]):
                if isinstance(tt, str):
                    types.append(tt)
                    if tt == "Product" and price is None:
                        offers = x.get("offers")
                        offers = offers[0] if isinstance(offers, list) and offers else offers
                        if isinstance(offers, dict):
                            try:
                                price = float(offers.get("price") if offers.get("price") not in (None, "") else (offers.get("lowPrice") or "nan"))
                            except (TypeError, ValueError):
                                price = None
            for k in ("@graph", "offers", "itemListElement"):
                if k in x:
                    walk(x[k])
    for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            walk(json.loads(tag.string or tag.get_text() or ""))
        except ValueError:
            continue
    return sorted(set(types)), (price if price == price else None)       # NaN check


def parse_signal(url: str, ptype: str, pg: Page | None, host: str) -> dict[str, Any]:
    """Everything the SEO rules need from one fetched page. A page that could not be fetched has status 0."""
    if pg is None:
        return {"url": url, "type": ptype, "status": 0, "title": "", "meta": "", "h1": 0, "canonical": "", "noindex": False, "jsonld": [], "jsonld_price": None, "words": 0, "links": [], "found_on": "", "content_hash": ""}
    soup = BeautifulSoup(pg.text, "lxml")
    t = soup.title.get_text(" ", strip=True) if soup.title else ""
    m = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
    robots = soup.find("meta", attrs={"name": re.compile("^robots$", re.I)})
    can = soup.find("link", attrs={"rel": lambda v: v and "canonical" in (v if isinstance(v, list) else [v])})
    noindex = bool(robots and "noindex" in (robots.get("content") or "").lower()) or "noindex" in (pg.headers.get("x-robots-tag", "") or "").lower()
    types, price = _ld_types_and_price(soup)
    links: list[str] = []
    for a in soup.find_all("a", href=True):
        h = urldefrag(urljoin(url, a["href"]))[0]
        u = urlparse(h)
        if u.scheme in ("http", "https") and u.netloc.removeprefix("www.") == host.removeprefix("www.") and h not in links and not re.search(r"\.(jpg|png|gif|webp|svg|css|js|pdf)(\?|$)", h, re.I):
            links.append(h)
        if len(links) >= 80:
            break
    text = soup.get_text(" ", strip=True)
    return {"url": url, "type": ptype, "status": pg.status, "title": t[:500], "meta": ((m.get("content") if m else "") or "")[:800], "h1": len(soup.find_all("h1")), "canonical": ((can.get("href") if can else "") or "")[:600],
            "noindex": noindex, "jsonld": types, "jsonld_price": price, "words": len(text.split()), "links": links, "found_on": "", "content_hash": hashlib.sha1(text.encode()).hexdigest()[:16]}


def _row(model: type, **kw: Any):
    return model(**kw)


def analyze_run(sm, run_id: str) -> dict[str, Any]:
    """Run every rule on a finished crawl and replace this run's findings and scores. Safe to run twice."""
    with sm() as s:
        run = s.get(CrawlRun, run_id)
        if not run:
            return {}
        store_id = run.store_id
        prows = list(s.scalars(select(StoreProduct).where(StoreProduct.run_id == run_id)))
        products = [dict(url=p.url, title=p.title, price=p.price, in_stock=p.in_stock, images=p.images, description_words=p.description_words, vendor=p.vendor, product_type=p.product_type, variants=p.variants) for p in prows]
        sim_items = [similarity.make_item(p.url, p.title, p.price, p.vendor, p.image) for p in prows]
        cols = [dict(handle=c.handle, title=c.title, url=c.url, declared_count=c.declared_count) for c in s.scalars(select(StoreCollection).where(StoreCollection.run_id == run_id))]
        edges = [(e.src, e.dst) for e in s.scalars(select(StoreEdge).where(StoreEdge.run_id == run_id, StoreEdge.rel == "in_collection"))]
        signals = [dict(url=x.url, type=x.type, status=x.status, title=x.title, meta=x.meta, h1=x.h1, canonical=x.canonical, noindex=x.noindex, jsonld=x.jsonld or [], jsonld_price=x.jsonld_price, words=x.words, found_on=x.found_on)
                   for x in s.scalars(select(PageSignal).where(PageSignal.run_id == run_id))]
        policy_urls = list(s.scalars(select(StorePage.url).where(StorePage.run_id == run_id, StorePage.type == "policy")))
        stats = dict(run.stats or {})
        audit = s.scalar(select(Audit).where(Audit.store_id == store_id, Audit.status == "done").order_by(Audit.created.desc()).limit(1))
        res = (audit.result or {}) if audit else {}
    prices = {p["url"]: p["price"] for p in products if p["price"] is not None}
    site = {"sitemap_found": bool(sum((stats.get("pages_discovered") or {}).values())), "skipped_by_robots": stats.get("skipped_by_robots", 0)}
    f_cat = R.catalog_findings(products) if products else []
    f_seo = R.seo_findings(signals, prices, site) if signals or not site["sitemap_found"] else []
    checks = res.get("checks") or []
    f_conv = R.conversion_findings(checks, policy_urls, site["sitemap_found"]) if checks else []
    by_url = {p["url"]: p for p in products}
    placements: dict[str, int] = {}
    for _, u in edges:
        placements[u] = placements.get(u, 0) + 1
    metrics = merch.collection_metrics(cols, edges, by_url, stats.get("collection_features") or {})
    f_merch = merch.collection_findings(metrics, placements, not stats.get("membership_partial")) if cols else []
    totals = {"product": len(products), "page": len([x for x in signals if x["type"] != "linked"]), "site": 1, "conv_page": res.get("pages_sampled", 0), "collection": len(cols)}
    snaps: dict[str, Any] = {}
    scores: dict[str, float | None] = {}
    for module, fs, have in (("catalog", f_cat, bool(products)), ("seo", f_seo, bool(signals)), ("conversion", f_conv, bool(checks)), ("merch", f_merch, bool(cols))):
        sc, detail = R.score_module(module, R.count_by_rule(fs), totals, have)
        scores[module] = sc
        snaps[module] = (sc, {"totals": totals, "rules": detail})
    snaps["overall"] = (R.overall(scores), {"modules": scores})
    all_f = f_cat + f_seo + f_conv + f_merch
    cl = similarity.clusters(sim_items) if len(sim_items) >= 2 else []
    with sm() as s:
        s.execute(delete(Finding).where(Finding.run_id == run_id))
        s.execute(delete(ScoreSnapshot).where(ScoreSnapshot.run_id == run_id))
        s.add_all([Finding(store_id=store_id, run_id=run_id, module=f["module"], rule_id=f["rule_id"], rule_version=f["rule_version"], entity_type=f["entity_type"], entity_ref=f["entity_ref"][:600], severity=f["severity"], evidence=f["evidence"]) for f in all_f])
        s.execute(delete(ProductCluster).where(ProductCluster.run_id == run_id))
        s.add_all([ProductCluster(store_id=store_id, run_id=run_id, kind=c["kind"], signature=similarity.signature(c), score=c["score"], size=c["size"], products=c["products"]) for c in cl])
        s.add_all([ScoreSnapshot(store_id=store_id, run_id=run_id, module=m, score=sc, detail=d, created=now()) for m, (sc, d) in snaps.items()])
        s.commit()
    n_opp = refresh_opportunities(sm, run_id, totals)
    return {"findings": len(all_f), "clusters": len(cl), "opportunities": n_opp, "scores": {m: v[0] for m, v in snaps.items()}}


def refresh_opportunities(sm, run_id: str, totals: dict[str, int]) -> int:
    """Rebuild a store's opportunities from this run's findings. A person's status (done, dismissed) is kept; one that disappears is marked resolved; one that comes back is reopened."""
    with sm() as s:
        run = s.get(CrawlRun, run_id)
        store_id = run.store_id
        fs = list(s.scalars(select(Finding).where(Finding.run_id == run_id)))
        gone = set(s.scalars(select(ClusterDismissal.signature).where(ClusterDismissal.store_id == store_id)))
        live = [c for c in s.scalars(select(ProductCluster).where(ProductCluster.run_id == run_id, ProductCluster.kind.in_(["exact", "near"]))) if c.signature not in gone]
        counts = R.count_by_rule([dict(rule_id=f.rule_id, entity_ref=f.entity_ref, evidence=f.evidence) for f in fs])
        built = opp_mod.build(counts, totals, len(live), sum(c.size for c in live))
        by_rule: dict[str, list[Finding]] = {}
        for f in fs:
            by_rule.setdefault(f.rule_id, []).append(f)
        existing = {o.key: o for o in s.scalars(select(Opportunity).where(Opportunity.store_id == store_id))}
        seen = set()
        for b in built:
            seen.add(b["key"])
            examples = []
            for r in b["rule_ids"]:
                for f in by_rule.get(r, [])[:2]:
                    examples.append({"finding_id": f.id, "rule_id": r, "entity_ref": f.entity_ref, "detail": {k: v for k, v in f.evidence.items() if isinstance(v, (int, float, str))}})
            if b["key"] == "duplicates":
                for c in live[:3]:
                    examples.append({"finding_id": None, "rule_id": f"cluster:{c.kind}", "entity_ref": c.products[0]["url"], "detail": {"kind": c.kind, "size": c.size}})
            evidence = {"rules": b["rule_counts"], "examples": examples[:8]}
            row = existing.get(b["key"])
            fields = dict(run_id=run_id, title=b["title"], area=b["area"], rule_ids=b["rule_ids"], affected=b["affected"], of_total=b["of_total"], severity=b["severity"], impact_kind=b["impact_kind"] if not (row and row.impact_kind == "measured") else "measured",
                          impact_label=b["impact_label"] if not (row and row.impact_kind == "measured") else row.impact_label, assumptions=b["assumptions"], confidence=b["confidence"], effort=b["effort"], priority=b["priority"], action=b["action"], evidence=evidence, updated=now())
            if row is None:
                s.add(Opportunity(id=new_id("op"), store_id=store_id, key=b["key"], status="open", **fields))
            else:
                for k, v in fields.items():
                    setattr(row, k, v)
                if row.status == "resolved":
                    row.status = "open"                    # it came back
        for key, row in existing.items():
            if key not in seen and row.status in ("open", "done"):
                row.status, row.updated = "resolved", now()
                row.evidence = {**(row.evidence or {}), "resolved_in_run": run_id}
        s.commit()
        return len(built)

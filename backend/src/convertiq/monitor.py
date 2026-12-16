"""Scheduled monitoring and regression alerts.

A schedule is a row with the next run time. `tick` starts a crawl for every due schedule and moves the time forward, so nothing is held in memory and a
restarted worker picks up where it left off. After each crawl, `after_crawl` compares it with the previous one and writes alerts as rows.
"""
from __future__ import annotations

import datetime as dt
import logging
import statistics
from typing import Any

from sqlalchemy import func, select, update

from . import queue as queue_mod, verify as verify_mod
from .db import Alert, Competitor, CompetitorProduct, CompetitorSnapshot, CrawlRun, Finding, Fix, PageSignal, ScoreSnapshot, Schedule, Store, StoreProduct, new_id, now

log = logging.getLogger("convertiq.monitor")
SCORE_DROP = 5.0           # points on the 0 to 100 scale
SHRINK = 0.2               # a loss of 20% of the catalog
MAX_REVERIFY = 25


def tick(sm, at: dt.datetime | None = None) -> int:
    """Start a crawl for every schedule that is due. Returns how many were started."""
    at = at or now()
    started = 0
    with sm() as s:
        due = list(s.scalars(select(Schedule).where(Schedule.enabled.is_(True), Schedule.next_run <= at)))
        for sc in due:
            # compare-and-set on next_run: if two workers tick at once, only one moves the time forward and starts the read
            won = s.execute(update(Schedule).where(Schedule.id == sc.id, Schedule.next_run == sc.next_run).values(next_run=at + dt.timedelta(hours=sc.interval_hours))).rowcount
            s.commit()
            if won != 1:
                continue
            active = s.scalar(select(CrawlRun).where(CrawlRun.store_id == sc.store_id, CrawlRun.status.in_(["queued", "running"])).limit(1))
            if active:
                continue                                  # a read is already under way; skip this slot rather than pile up
            run = CrawlRun(id=new_id("cr"), store_id=sc.store_id, status="queued")
            s.add(run)
            s.flush()
            sc.last_run_id = run.id
            queue_mod.enqueue(s, "crawl", {"run_id": run.id}, f"crawl:{run.id}")
            started += 1
        s.commit()
    return started


def snapshot(s, run_id: str) -> dict[str, Any]:
    scores = {m: sc for m, sc in s.execute(select(ScoreSnapshot.module, ScoreSnapshot.score).where(ScoreSnapshot.run_id == run_id)).all()}
    rules = dict(s.execute(select(Finding.rule_id, func.count()).where(Finding.run_id == run_id).group_by(Finding.rule_id)).all())
    sev = {r: sv for r, sv in s.execute(select(Finding.rule_id, Finding.severity).where(Finding.run_id == run_id).distinct()).all()}
    return {"scores": scores, "rules": rules, "severity": sev, "products": s.scalar(select(func.count()).select_from(StoreProduct).where(StoreProduct.run_id == run_id)) or 0,
            "noindex": s.scalar(select(func.count()).select_from(PageSignal).where(PageSignal.run_id == run_id, PageSignal.noindex.is_(True))) or 0}


def detect(prev: dict[str, Any], cur: dict[str, Any]) -> list[dict[str, Any]]:
    """Pure comparison of two snapshots. Returns alert dicts (kind, severity, title, detail, evidence, suffix)."""
    out: list[dict[str, Any]] = []
    for m, now_s in cur["scores"].items():
        was = prev["scores"].get(m)
        if was is not None and now_s is not None and was - now_s >= SCORE_DROP:
            out.append({"kind": "score_drop", "severity": "high" if m == "overall" or was - now_s >= 15 else "medium", "suffix": f"score:{m}",
                        "title": f"{m.capitalize()} score fell from {round(was)} to {round(now_s)}", "detail": "Compare the two reads in Health to see which findings are new.", "evidence": {"module": m, "before": was, "after": now_s}})
    new_rules = [r for r, n in cur["rules"].items() if n and not prev["rules"].get(r) and cur["severity"].get(r) == "high"]
    for r in sorted(new_rules):
        out.append({"kind": "new_findings", "severity": "high", "suffix": f"rule:{r}", "title": f"New high severity finding: {r}", "detail": f"{cur['rules'][r]} item(s) now affected; none were in the previous read.", "evidence": {"rule_id": r, "count": cur["rules"][r]}})
    if prev["products"] >= 10 and cur["products"] <= prev["products"] * (1 - SHRINK):
        out.append({"kind": "catalog_shrunk", "severity": "high", "suffix": "products", "title": f"Product count fell from {prev['products']} to {cur['products']}",
                    "detail": "Products may have been removed, hidden or blocked from the public catalog.", "evidence": {"before": prev["products"], "after": cur["products"]}})
    if cur["noindex"] > prev["noindex"]:
        out.append({"kind": "new_findings", "severity": "high", "suffix": "noindex", "title": f"{cur['noindex'] - prev['noindex']} more page(s) are set to noindex", "detail": "Search engines are told to ignore these pages.", "evidence": {"before": prev["noindex"], "after": cur["noindex"]}})
    return out


def _add(s, store_id: str, run_id: str, a: dict[str, Any]) -> bool:
    key = f"{a['suffix']}:{run_id}"
    if s.scalar(select(Alert.id).where(Alert.store_id == store_id, Alert.key == key)):
        return False
    s.add(Alert(id=new_id("al"), store_id=store_id, key=key, kind=a["kind"], severity=a["severity"], title=a["title"], detail=a["detail"], evidence=a["evidence"], run_id=run_id))
    return True


def after_crawl(sm, run_id: str, delay: float = 0.25, fetcher=None) -> int:
    """Compare this read with the one before it and re-check fixes already applied. Returns the number of new alerts."""
    n = 0
    with sm() as s:
        run = s.get(CrawlRun, run_id)
        if not run or run.status not in ("done", "partial"):
            if run and run.status in ("blocked", "failed"):
                n += int(_add(s, run.store_id, run_id, {"kind": "crawl_problem", "severity": "medium", "suffix": "crawl", "title": "The scheduled read could not complete", "detail": (run.error or "Nothing public could be read.")[:300], "evidence": {"status": run.status}}))
                s.commit()
            return n
        store_id = run.store_id
        prev_run = s.scalar(select(CrawlRun).where(CrawlRun.store_id == store_id, CrawlRun.status.in_(["done", "partial"]), CrawlRun.created < run.created).order_by(CrawlRun.created.desc()).limit(1))
        if prev_run:
            for a in detect(snapshot(s, prev_run.id), snapshot(s, run_id)):
                n += int(_add(s, store_id, run_id, a))
        s.commit()
        fixes = [f.id for f in s.scalars(select(Fix).where(Fix.store_id == store_id, Fix.status.in_(["applied", "verified"])).limit(MAX_REVERIFY))]
    for fid in fixes:
        try:
            with sm() as s:
                was = s.get(Fix, fid).status
            r = verify_mod.verify_fix(sm, fid, delay=delay, fetcher=fetcher)["result"]
        except Exception:
            log.exception("re-verify failed for %s", fid)
            continue
        if r == "regressed" or (was == "verified" and r == "not_found"):
            with sm() as s:
                f = s.get(Fix, fid)
                n += int(_add(s, store_id, run_id, {"kind": "fix_regressed", "severity": "high", "suffix": f"fix:{fid}", "title": f"A change you made is gone: {f.proposed.get('field', f.kind)}",
                                                    "detail": f"{f.entity_ref} no longer shows the approved change. A theme update or an edit may have undone it.", "evidence": {"fix_id": fid, "result": r}}))
                s.commit()
    return n


def stats_of(products: list[Any]) -> dict[str, Any]:
    prices = [p.price for p in products if p.price]
    known = [p for p in products if p.in_stock is not None]
    n = len(products)
    share = lambda k: round(sum(1 for p in products if k(p)) / n, 3) if n else None            # noqa: E731
    words = sorted(getattr(p, "description_words", 0) or 0 for p in products)
    return {"products": n, "priced": len(prices), "price_median": round(statistics.median(prices), 2) if prices else None, "price_min": min(prices) if prices else None, "price_max": max(prices) if prices else None,
            "in_stock_share": round(sum(1 for p in known if p.in_stock) / len(known), 3) if known else None,
            "thin_share": share(lambda p: (getattr(p, "description_words", 0) or 0) < 30), "few_images_share": share(lambda p: (getattr(p, "images", 0) or 0) < 3),
            "photo_share": share(lambda p: bool(getattr(p, "image", None))), "words_median": words[len(words) // 2] if words else None}


# metric, label, kind, better ("high" or "low"): the rows of the side-by-side
COMPARE_ROWS = [("products", "Products", "count", None), ("price_median", "Median price", "money", None), ("in_stock_share", "In stock", "pct", "high"),
                ("thin_share", "Thin descriptions (under 30 words)", "pct", "low"), ("few_images_share", "Fewer than 3 images", "pct", "low"),
                ("photo_share", "Have a main photo", "pct", "high"), ("words_median", "Median description length (words)", "count", "high")]


def gaps(mine: dict[str, Any] | None, theirs: dict[str, Any] | None, host: str) -> list[str]:
    """Plain sentences about where a competitor is ahead, from the two sets of numbers only. Empty when nothing is clearly ahead."""
    if not mine or not theirs:
        return []
    out: list[str] = []
    for m, label, _kind, better in COMPARE_ROWS:
        a, b = mine.get(m), theirs.get(m)
        if better is None or a is None or b is None:
            continue
        if better == "high" and b - a >= 0.1 * max(abs(a), 0.01) + (0.05 if m.endswith("share") else 0):
            out.append(f"{host} is ahead on {label.lower()}: {_fmt(b, m)} against your {_fmt(a, m)}.")
        elif better == "low" and a - b >= 0.05 and a > b:
            out.append(f"{host} has fewer products with {label.lower()}: {_fmt(b, m)} against your {_fmt(a, m)}.")
    return out[:4]


def _fmt(v: float, metric: str) -> str:
    return f"{round(v * 100)}%" if metric.endswith("share") else f"{v:g}"


def competitor_changes(prev: dict[str, Any] | None, cur: dict[str, Any]) -> list[str]:
    """Plain-language differences between two reads of a competitor. Only catalog facts; changes under 10% are noise."""
    if not prev:
        return []
    out = []
    a, b = prev.get("products") or 0, cur.get("products") or 0
    if a and abs(b - a) / a >= 0.1:
        out.append(f"Product count moved from {a} to {b}.")
    a, b = prev.get("price_median"), cur.get("price_median")
    if a and b and abs(b - a) / a >= 0.1:
        out.append(f"Median price moved from {a} to {b}.")
    return out


MAX_COMP_PRODUCTS = 1500


def read_competitor(payload: dict[str, Any], ctx) -> None:
    """Job: read a competitor's public catalog (robots.txt honoured, same politeness as our own crawl) and store summary numbers only."""
    from .config import get_settings
    from .crawl import Crawler, discover, read_catalog
    with ctx.sm() as s:
        comp = s.get(Competitor, payload["competitor_id"])
        if not comp:
            return
        origin, cid, store_id = comp.url.rstrip("/"), comp.id, comp.store_id
    c = Crawler(origin, delay=float(payload.get("delay", get_settings().crawl_delay)), budget=90.0, beat=ctx.beat)
    c.load_robots()
    if c.robots.status == "unreachable" or not c.robots.can(f"{origin}/"):
        stats, status = {"note": "robots.txt does not allow automated reading, so nothing was read."}, "blocked"
    else:
        pages = discover(c)
        products, source, _ = read_catalog(c, [u for u, t in pages if t == "product"])
        status = "done" if products else "blocked"
        stats = {**stats_of(products), "source": source, "sample": source.endswith("(sample)")}
        if stats["sample"]:        # a sample read from product pages' markup has no reliable stock, description or photo counts: say nothing about them rather than a false 0% or 100%
            stats.update({k: None for k in ("in_stock_share", "thin_share", "few_images_share", "words_median")})
        if not products:
            stats["note"] = "No public product list could be read."
    with ctx.sm() as s:
        prev = s.scalars(select(CompetitorSnapshot).where(CompetitorSnapshot.competitor_id == cid, CompetitorSnapshot.status == "done").order_by(CompetitorSnapshot.id.desc())).first()
        snap = CompetitorSnapshot(competitor_id=cid, status=status, stats=stats)
        s.add(snap)
        s.flush()
        if status == "done":
            s.execute(CompetitorProduct.__table__.delete().where(CompetitorProduct.competitor_id == cid))
            s.add_all([CompetitorProduct(competitor_id=cid, url=p.url[:600], title=p.title[:500], price=p.price, currency=p.currency, in_stock=p.in_stock, image=(p.image or None) and p.image[:600],
                                         product_type=(p.extra.get("type") or None) and str(p.extra.get("type"))[:200]) for p in products[:MAX_COMP_PRODUCTS] if p.url])
        if status == "done":
            for i, msg in enumerate(competitor_changes(prev.stats if prev else None, stats)):
                s.add(Alert(id=new_id("al"), store_id=store_id, key=f"competitor:{cid}:{snap.id}:{i}", kind="competitor_change", severity="low", title=f"{origin.split('//')[-1]}: " + msg, detail="Changes under 10% are ignored.", evidence={"competitor_id": cid}))
        s.commit()

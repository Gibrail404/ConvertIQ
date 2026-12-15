"""Score the rule engine end to end on the planted store: crawl it, run every rule, compare findings with what was planted."""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import select

from convertiq import rules as R
from convertiq.db import CrawlRun, Finding, ScoreSnapshot

from . import planted
from .catalog_fixtures import serve_dynamic
from .crawl_eval import make_db, run_one


def run() -> dict[str, Any]:
    url, stop = serve_dynamic(planted.handler)
    try:
        sm = make_db()
        rid = run_one(sm, url)
        with sm() as s:
            got: dict[str, set[str]] = defaultdict(set)
            fs = list(s.scalars(select(Finding).where(Finding.run_id == rid)))
            for f in fs:
                got[f.rule_id].add(f.entity_ref)
            status = s.get(CrawlRun, rid).status
            scores = {x.module: x.score for x in s.scalars(select(ScoreSnapshot).where(ScoreSnapshot.run_id == rid))}
            snaps = {x.module: x for x in s.scalars(select(ScoreSnapshot).where(ScoreSnapshot.run_id == rid))}
    finally:
        stop()
    want = planted.expected(url)
    rows, tp, fp, fn = [], 0, 0, 0
    rule_ids = sorted(set(want) | {r for r in got if r.startswith(("cat.", "seo."))})
    for rid_ in rule_ids:
        w, g = want.get(rid_, set()), got.get(rid_, set())
        tp += len(w & g); fp += len(g - w); fn += len(w - g)
        rows.append({"rule": rid_, "planted": len(w), "found": len(g), "missed": sorted(w - g), "extra": sorted(g - w)})
    # every score must be reproducible from the stored per-rule detail
    repro = True
    for module, snap in snaps.items():
        if module == "overall" or snap.score is None:
            continue
        counts = {k: v["affected"] for k, v in snap.detail["rules"].items()}
        again, _ = R.score_module(module, counts, snap.detail["totals"])
        repro = repro and again == snap.score
    return {"status": status, "rules_tested": len(want), "planted": sum(len(v) for v in want.values()), "precision": tp / max(1, tp + fp), "recall": tp / max(1, tp + fn), "rows": rows, "scores": scores, "scores_reproducible": repro}

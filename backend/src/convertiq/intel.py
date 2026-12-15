"""Intelligence endpoints: scores, findings, SEO audit, rules catalogue. Registered onto the main app with shared dependencies."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from fastapi import Depends, HTTPException
from sqlalchemy import func, select

from . import analysis, rules as R
from .db import Finding, PageSignal, ScoreSnapshot, User

SEO_CATEGORIES = [
    ("Titles", ["seo.missing_title", "seo.title_length", "seo.duplicate_title"]),
    ("Meta descriptions", ["seo.missing_meta", "seo.meta_length", "seo.duplicate_meta"]),
    ("Headings", ["seo.missing_h1", "seo.multiple_h1"]),
    ("Canonical links", ["seo.missing_canonical", "seo.canonical_mismatch"]),
    ("Structured data", ["seo.no_structured_data", "seo.structured_price_mismatch"]),
    ("Indexability", ["seo.noindex_commercial", "seo.robots_blocks_catalog", "seo.no_sitemap"]),
    ("Links and status", ["seo.http_error", "seo.broken_internal_link"]),
]


def rule_out(r: dict[str, Any]) -> dict[str, Any]:
    return {k: r[k] for k in ("id", "module", "entity", "title", "why", "weight", "severity", "version")}


def register(app, ctx: SimpleNamespace) -> None:
    db, current_user, own_store, readable_run = ctx.db, ctx.current_user, ctx.own_store, ctx.readable_run

    @app.get("/v1/rules")
    def rules_catalogue():
        """Every rule, its weight and version. Scores are computed only from these."""
        return {"rules": [rule_out(r) for r in R.RULES.values()], "severity_weight": R.SEVERITY_WEIGHT,
                "score_formula": "score = 100 x (1 - penalty / maximum). penalty = sum of rule weight x share of items affected. maximum = sum of the weights of the rules that apply. Overall = catalog 35%, SEO 35%, conversion 30% (modules without data are left out)."}

    @app.get("/v1/stores/{store_id}/overview")
    def overview(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        run = readable_run(s, st.id)
        if not run:
            return {"run_id": None}
        snaps = {x.module: x for x in s.scalars(select(ScoreSnapshot).where(ScoreSnapshot.run_id == run.id))}
        history = list(s.scalars(select(ScoreSnapshot).where(ScoreSnapshot.store_id == st.id).order_by(ScoreSnapshot.created.desc()).limit(60)))
        by_run: dict[str, dict[str, Any]] = {}
        for h in history:
            by_run.setdefault(h.run_id, {"run_id": h.run_id, "created": h.created.isoformat()})[h.module] = h.score
        trend = sorted(by_run.values(), key=lambda x: x["created"])[-12:]
        prev = trend[-2] if len(trend) >= 2 and trend[-1]["run_id"] == run.id else None
        scores = {m: {"score": x.score, "delta": (round(x.score - prev[m], 1) if prev and x.score is not None and prev.get(m) is not None else None)} for m, x in snaps.items()}
        weakest = []
        for m in ("catalog", "seo", "conversion"):
            for rid, d in (snaps[m].detail.get("rules", {}) if m in snaps else {}).items():
                weakest.append({"rule_id": rid, "module": m, "title": R.RULES[rid]["title"], "affected": d["affected"], "of": d["of"], "penalty": d["penalty"], "severity": R.RULES[rid]["severity"]})
        weakest.sort(key=lambda x: -x["penalty"])
        totals = (snaps["catalog"].detail.get("totals") if "catalog" in snaps else None) or {}
        sev = dict(s.execute(select(Finding.severity, func.count()).where(Finding.run_id == run.id).group_by(Finding.severity)).all())
        return {"run_id": run.id, "created": run.created.isoformat(), "scores": scores, "trend": trend, "weakest": weakest[:8], "totals": totals, "findings_by_severity": sev,
                "coverage": {"stopped_at_time_budget": bool((run.stats or {}).get("budget_hit")), "pages_fetched": (run.stats or {}).get("pages_fetched")}}

    @app.get("/v1/stores/{store_id}/findings")
    def findings(store_id: str, module: str = "", rule: str = "", limit: int = 50, offset: int = 0, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        run = readable_run(s, st.id)
        if not run:
            return {"run_id": None, "total": 0, "items": []}
        cond = [Finding.run_id == run.id]
        if module:
            cond.append(Finding.module == module)
        if rule:
            cond.append(Finding.rule_id == rule)
        total = s.scalar(select(func.count()).select_from(Finding).where(*cond)) or 0
        sev_order = {"high": 0, "medium": 1, "low": 2}
        rows = s.scalars(select(Finding).where(*cond).order_by(Finding.id).limit(max(1, min(limit, 200))).offset(max(0, offset))).all()
        rows = sorted(rows, key=lambda f: sev_order.get(f.severity, 3))
        return {"run_id": run.id, "total": total, "items": [{"id": f.id, "module": f.module, "rule_id": f.rule_id, "rule_title": R.RULES.get(f.rule_id, {}).get("title", f.rule_id), "why": R.RULES.get(f.rule_id, {}).get("why", ""),
                                                             "rule_version": f.rule_version, "entity_type": f.entity_type, "entity_ref": f.entity_ref, "severity": f.severity, "evidence": f.evidence} for f in rows]}

    @app.get("/v1/stores/{store_id}/seo")
    def seo(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        run = readable_run(s, st.id)
        if not run:
            return {"run_id": None}
        fs = [dict(module=f.module, rule_id=f.rule_id, entity_type=f.entity_type, entity_ref=f.entity_ref, severity=f.severity, evidence=f.evidence) for f in s.scalars(select(Finding).where(Finding.run_id == run.id, Finding.module == "seo"))]
        pages = [(x.url, x.type, x.status) for x in s.execute(select(PageSignal.url, PageSignal.type, PageSignal.status).where(PageSignal.run_id == run.id, PageSignal.type != "linked")).all()]
        counts = R.count_by_rule(fs)
        cats = []
        for name, ids in SEO_CATEGORIES:
            items = [{"rule_id": i, "title": R.RULES[i]["title"], "affected": counts.get(i, 0), "severity": R.RULES[i]["severity"]} for i in ids]
            worst = max((x for x in items if x["affected"]), key=lambda x: R.SEVERITY_WEIGHT[x["severity"]], default=None)
            cats.append({"name": name, "status": "ok" if not worst else {"high": "critical", "medium": "warning", "low": "info"}[worst["severity"]], "rules": items})
        by_type: dict[str, int] = {}
        for _, t, _ in pages:
            by_type[t] = by_type.get(t, 0) + 1
        return {"run_id": run.id, "pages_fetched": len(pages), "by_type": by_type, "page_status": R.page_health(fs, [u for u, _, _ in pages]), "categories": cats,
                "note": "Read from a sample of pages (home, collections, up to 30 products, policy pages) plus internal links found on them. Core Web Vitals are not measured here."}

    @app.post("/v1/stores/{store_id}/analyze")
    def reanalyze(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        """Run the rules again on the latest crawl, for example after the audit finished or a rule changed. No new requests to the store."""
        st = own_store(store_id, user, s)
        run = readable_run(s, st.id)
        if not run:
            raise HTTPException(404, "Read the catalog first.")
        return analysis.analyze_run(ctx.SessionLocal, run.id)

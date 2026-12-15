"""Intelligence endpoints: scores, findings, SEO audit, rules catalogue. Registered onto the main app with shared dependencies."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from fastapi import Depends, HTTPException
from sqlalchemy import func, select

from . import analysis, diagnose as diagnose_mod, merch as merch_mod, opportunities as opp_mod, rules as R, similarity
from .db import ClusterDismissal, Opportunity, Finding, PageSignal, ProductCluster, ScoreSnapshot, StoreCollection, StoreEdge, StoreProduct, User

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
                "score_formula": "score = 100 x (1 - penalty / maximum). penalty = sum of rule weight x share of items affected. maximum = sum of the weights of the rules that apply. Overall = catalog 30%, SEO 30%, conversion 25%, merchandising 15% (modules without data are left out)."}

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
        for m in ("catalog", "seo", "conversion", "merch"):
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


    # ---------- merchandising and similarity ----------
    def _merch_inputs(s, run):
        prows = list(s.scalars(select(StoreProduct).where(StoreProduct.run_id == run.id)))
        products = {p.url: dict(url=p.url, title=p.title, price=p.price, in_stock=p.in_stock, vendor=p.vendor, image=p.image) for p in prows}
        cols = [dict(handle=c.handle, title=c.title, url=c.url, declared_count=c.declared_count) for c in s.scalars(select(StoreCollection).where(StoreCollection.run_id == run.id))]
        edges = [(e.src, e.dst) for e in s.scalars(select(StoreEdge).where(StoreEdge.run_id == run.id, StoreEdge.rel == "in_collection"))]
        return products, cols, edges

    @app.get("/v1/stores/{store_id}/merchandising")
    def merchandising(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        run = readable_run(s, st.id)
        if not run:
            return {"run_id": None, "collections": []}
        products, cols, edges = _merch_inputs(s, run)
        metrics = merch_mod.collection_metrics(cols, edges, products, (run.stats or {}).get("collection_features") or {})
        fs = {}
        for f in s.scalars(select(Finding).where(Finding.run_id == run.id, Finding.module == "merch", Finding.entity_type == "collection")):
            fs.setdefault(f.entity_ref, []).append({"rule_id": f.rule_id, "title": R.RULES[f.rule_id]["title"], "severity": f.severity})
        for m in metrics:
            m["issues"] = fs.get(m["handle"], [])
        placements = s.scalar(select(func.count()).select_from(Finding).where(Finding.run_id == run.id, Finding.rule_id == "merch.over_placed")) or 0
        return {"run_id": run.id, "collections": metrics, "over_placed_products": placements, "objectives": merch_mod.OBJECTIVES,
                "note": "Built from the public catalog only: price, availability, brand and which products sit in which collection. No sales or traffic data."}

    @app.get("/v1/stores/{store_id}/collections/{handle}/optimize")
    def optimize(store_id: str, handle: str, objective: str = "availability_first", s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        run = readable_run(s, st.id)
        if not run:
            raise HTTPException(404, "Read the catalog first.")
        if objective not in merch_mod.OBJECTIVES:
            raise HTTPException(422, "Unknown objective.")
        products, _, edges = _merch_inputs(s, run)
        rows = [products[u] for h, u in edges if h == handle and u in products]
        if not rows:
            raise HTTPException(404, "No products were read for this collection.")
        prev = merch_mod.preview_order(rows, objective)
        info = {u: {"title": products[u]["title"], "price": products[u]["price"], "in_stock": products[u]["in_stock"], "image": products[u]["image"]} for u in prev["after"][:60]}
        info.update({u: {"title": products[u]["title"], "price": products[u]["price"], "in_stock": products[u]["in_stock"], "image": products[u]["image"]} for u in prev["before"][:60]})
        return {**prev, "before": prev["before"][:60], "after": prev["after"][:60], "products": info}

    @app.get("/v1/stores/{store_id}/clusters")
    def list_clusters(store_id: str, kind: str = "", dismissed: bool = False, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        run = readable_run(s, st.id)
        if not run:
            return {"run_id": None, "items": [], "counts": {}}
        gone = set(s.scalars(select(ClusterDismissal.signature).where(ClusterDismissal.store_id == st.id)))
        rows = [c for c in s.scalars(select(ProductCluster).where(ProductCluster.run_id == run.id))]
        counts: dict[str, int] = {}
        items = []
        for c in rows:
            is_gone = c.signature in gone
            if is_gone != dismissed:
                continue
            counts[c.kind] = counts.get(c.kind, 0) + 1
            if kind and c.kind != kind:
                continue
            items.append({"id": c.id, "kind": c.kind, "score": c.score, "size": c.size, "signature": c.signature, "products": c.products})
        items.sort(key=lambda c: ({"exact": 0, "variant": 1, "near": 2}[c["kind"]], -c["size"]))
        return {"run_id": run.id, "counts": counts, "items": items[:200],
                "explain": {"exact": "Same words, brand and price.", "near": f"Very similar wording (at least {int(similarity.NEAR_THRESHOLD * 100)}% overlap) and brand; price within range.", "variant": "Same product name apart from a colour or size word."}}

    def _cluster(s, st, cid: int) -> ProductCluster:
        c = s.get(ProductCluster, cid)
        if not c or c.store_id != st.id:
            raise HTTPException(404, "Not found.")
        return c

    @app.post("/v1/stores/{store_id}/clusters/{cid}/dismiss")
    def dismiss_cluster(store_id: str, cid: int, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        c = _cluster(s, st, cid)
        if not s.scalar(select(ClusterDismissal).where(ClusterDismissal.store_id == st.id, ClusterDismissal.signature == c.signature)):
            s.add(ClusterDismissal(store_id=st.id, signature=c.signature))
            s.commit()
        return {"ok": True}

    @app.post("/v1/stores/{store_id}/clusters/{cid}/restore")
    def restore_cluster(store_id: str, cid: int, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        c = _cluster(s, st, cid)
        s.query(ClusterDismissal).filter(ClusterDismissal.store_id == st.id, ClusterDismissal.signature == c.signature).delete()
        s.commit()
        return {"ok": True}

    _index_cache: dict[str, Any] = {}

    @app.get("/v1/stores/{store_id}/similar")
    def similar(store_id: str, url: str, k: int = 8, s=Depends(db), user: User = Depends(current_user)):
        """Products most like the given one, by wording. The index is built once per crawl and kept in memory."""
        st = own_store(store_id, user, s)
        run = readable_run(s, st.id)
        if not run:
            raise HTTPException(404, "Read the catalog first.")
        if run.id not in _index_cache:
            if len(_index_cache) > 8:
                _index_cache.clear()
            rows = list(s.scalars(select(StoreProduct).where(StoreProduct.run_id == run.id)))
            _index_cache[run.id] = similarity.Index([similarity.make_item(p.url, p.title, p.price, p.vendor, p.image) for p in rows])
        idx = _index_cache[run.id]
        me = next((i for i in idx.items if i.url == url), None)
        if not me:
            raise HTTPException(404, "Product not found.")
        return {"url": url, "similar": idx.search(me.title, max(1, min(k, 20)), me.price, me.vendor, exclude_url=url)}


    # ---------- growth opportunities ----------
    def op_out(o: Opportunity) -> dict[str, Any]:
        return {"id": o.id, "key": o.key, "title": o.title, "area": o.area, "severity": o.severity, "affected": o.affected, "of_total": o.of_total, "impact_kind": o.impact_kind, "impact_label": o.impact_label,
                "assumptions": o.assumptions or [], "confidence": o.confidence, "effort": o.effort, "priority": o.priority, "status": o.status, "action": o.action, "evidence": o.evidence, "explanation": o.explanation,
                "experiment_id": o.experiment_id, "updated": o.updated.isoformat()}

    @app.get("/v1/opportunity-model")
    def opportunity_model():
        return opp_mod.model_description()

    @app.get("/v1/stores/{store_id}/opportunities")
    def opportunities(store_id: str, view: str = "recommended", s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        rows = list(s.scalars(select(Opportunity).where(Opportunity.store_id == st.id)))
        rows.sort(key=lambda o: -o.priority)
        if view == "recommended":
            rows = [o for o in rows if o.status == "open"][:5]
        elif view == "verification":
            rows = [o for o in rows if o.status in ("done", "resolved")]
        elif view != "all":
            raise HTTPException(422, "view must be recommended, all or verification.")
        items = []
        for o in rows:
            d = op_out(o)
            if view == "verification":
                d["verification"] = "No longer found in the latest read." if o.status == "resolved" else "Marked done, but the latest read still finds it. Read the store again after the change."
            items.append(d)
        counts = dict(s.execute(select(Opportunity.status, func.count()).where(Opportunity.store_id == st.id).group_by(Opportunity.status)).all())
        return {"view": view, "counts": counts, "items": items}

    def _op(s, st, oid: str) -> Opportunity:
        o = s.get(Opportunity, oid)
        if not o or o.store_id != st.id:
            raise HTTPException(404, "Not found.")
        return o

    @app.post("/v1/stores/{store_id}/opportunities/{oid}/status")
    def set_status(store_id: str, oid: str, body: dict[str, Any], s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        o = _op(s, st, oid)
        new = str(body.get("status", ""))
        if new not in ("open", "done", "dismissed"):
            raise HTTPException(422, "status must be open, done or dismissed.")
        o.status = new
        s.commit()
        return op_out(o)

    @app.post("/v1/stores/{store_id}/opportunities/{oid}/diagnose")
    def diagnose_op(store_id: str, oid: str, s=Depends(db), user: User = Depends(current_user)):
        """Explain the opportunity. Uses the owner's Gemini key when set; otherwise (or if the AI text fails the checks) the rule-based explanation."""
        st = own_store(store_id, user, s)
        o = _op(s, st, oid)
        if not ctx.limiter.allow("diagnose:" + user.id, 40, 3600):
            raise HTTPException(429, "Too many explanations this hour. Try again later.")
        llm, calls = ctx.llm_for(s, user.id)
        out = diagnose_mod.diagnose(op_out(o), llm)
        if calls:
            ctx.record_calls(s, user.id, calls)
        o.explanation = out
        s.commit()
        return out

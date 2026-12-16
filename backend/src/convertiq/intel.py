"""Intelligence endpoints: scores, findings, SEO audit, rules catalogue. Registered onto the main app with shared dependencies."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from fastapi import BackgroundTasks, Depends, HTTPException
from sqlalchemy import func, select

from . import ask as ask_mod, benchmark as bench_mod, speed as speed_mod, discover as discover_mod, monitor as monitor_mod, fixes as fix_mod, verify as verify_mod, analysis, diagnose as diagnose_mod, merch as merch_mod, opportunities as opp_mod, rules as R, similarity
from .referee import pct as referee_pct
from .db import Alert, BrandGuidelines, Competitor, CompetitorProduct, CompetitorSnapshot, CompetitorSuggestion, UserSecret, now, Schedule, Store, Fix, Verification, ClusterDismissal, Opportunity, Finding, PageSignal, ProductCluster, ScoreSnapshot, StoreCollection, StoreEdge, StoreProduct, User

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


    # ---------- fixes: proposed by ConvertIQ, applied only by a person ----------
    import csv
    import io
    from fastapi.responses import Response
    from .db import new_id, now

    EDITABLE_LIMITS = {"page_title": (10, 70), "meta_description": (50, 170), "product_description": (30, 1200), "h1": (3, 150)}

    def fix_out(f: Fix, history: list[Verification] | None = None) -> dict[str, Any]:
        d = {"id": f.id, "opportunity_id": f.opportunity_id, "kind": f.kind, "field": fix_mod.KIND_FIELD[f.kind], "entity_ref": f.entity_ref, "rule_id": f.rule_id, "current": f.current, "proposed": f.proposed,
             "status": f.status, "source": f.source, "note": f.note, "updated": f.updated.isoformat()}
        if history is not None:
            d["verifications"] = [{"result": v.result, "evidence": v.evidence, "at": v.created.isoformat()} for v in history]
        return d

    def _fix(s, st, fid: str) -> Fix:
        f = s.get(Fix, fid)
        if not f or f.store_id != st.id:
            raise HTTPException(404, "Not found.")
        return f

    @app.post("/v1/stores/{store_id}/fixes/generate")
    def generate_fixes(store_id: str, body: dict[str, Any] | None = None, s=Depends(db), user: User = Depends(current_user)):
        """Draft fixes for what the latest read found. Nothing is applied. Titles, meta descriptions, canonicals and structured data are built from catalog data by rule; descriptions need the AI and strict checks."""
        st = own_store(store_id, user, s)
        run = readable_run(s, st.id)
        if not run:
            raise HTTPException(409, "Read the store's catalog first.")
        want_kinds = None
        op_id = (body or {}).get("opportunity_id")
        if op_id:
            op = s.get(Opportunity, op_id)
            if not op or op.store_id != st.id:
                raise HTTPException(404, "Not found.")
            want_kinds = {fix_mod.RULE_TO_KIND[r] for r in op.rule_ids if r in fix_mod.RULE_TO_KIND}
            if not want_kinds:
                raise HTTPException(422, "This opportunity needs a manual change; ConvertIQ has no draft for it.")
        findings = list(s.scalars(select(Finding).where(Finding.run_id == run.id, Finding.rule_id.in_(list(fix_mod.RULE_TO_KIND)))))
        products = {p.url: p for p in s.scalars(select(StoreProduct).where(StoreProduct.run_id == run.id))}
        sigs = {x.url: x for x in s.scalars(select(PageSignal).where(PageSignal.run_id == run.id))}
        existing = {(f.kind, f.entity_ref) for f in s.scalars(select(Fix).where(Fix.store_id == st.id, Fix.status.in_(["draft", "approved", "applied", "verified", "needs_ai"])))}
        llm, calls = ctx.llm_for(s, user.id)
        bg_row = s.get(BrandGuidelines, user.id)
        guidelines = bg_row.text if bg_row else ""
        limit = min(int((body or {}).get("limit", 25)), 50)
        ai_budget, made, skipped = 5, [], {"no_product_data": 0, "already_drafted": 0, "ai_limit": 0}
        for f in findings:
            kind = fix_mod.RULE_TO_KIND[f.rule_id]
            if want_kinds is not None and kind not in want_kinds:
                continue
            ref = f.entity_ref
            p = products.get(ref)
            if p is None:
                skipped["no_product_data"] += 1
                continue
            if (kind, ref) in existing:
                skipped["already_drafted"] += 1
                continue
            if len(made) >= limit:
                break
            sg = sigs.get(ref)
            pd = dict(title=p.title, vendor=p.vendor, product_type=p.product_type, price=p.price, currency=p.currency, url=p.url, image=p.image, in_stock=p.in_stock)
            current: dict[str, Any] = {}
            status, source, note = "draft", "rules", ""
            if kind == "page_title":
                current, text = {"text": sg.title if sg else ""}, fix_mod.gen_title(p.title, p.vendor, st.name)
            elif kind == "meta_description":
                current, text = {"text": sg.meta if sg else ""}, fix_mod.gen_meta(p.title, p.vendor, p.price, p.currency, st.host)
            elif kind == "h1":
                current, text = {"h1_count": sg.h1 if sg else 0}, p.title
                note = "Use the product title as the single main heading on the page."
            elif kind == "canonical":
                current, text = {"text": sg.canonical if sg else ""}, fix_mod.self_url(p.url)
            elif kind == "structured_data":
                current, text = {"types": sg.jsonld if sg else []}, fix_mod.gen_jsonld(pd)
                note = "Paste this into the product template. Check the result with Google's Rich Results Test."
            else:
                current = {"words": p.description_words}
                if ai_budget <= 0:
                    skipped["ai_limit"] += 1
                    continue
                ai_budget -= 1 if llm else 0
                text, problems = fix_mod.gen_description(pd, llm, guidelines)
                if text is None:
                    status, text, note, source = "needs_ai", "", " ".join(problems), "rules"
                else:
                    source = "ai"
                    note = "Written by the AI from the product's own data and checked: length, no invented numbers, no unbacked claims. Read it and correct anything wrong before approving."
            fx = Fix(id=new_id("fx"), store_id=st.id, opportunity_id=op_id, kind=kind, entity_ref=ref, rule_id=f.rule_id, current=current,
                     proposed={"text": text, "field": fix_mod.KIND_FIELD[kind], "where": fix_mod.where_for(st.platform, kind)}, status=status, source=source, note=note)
            s.add(fx)
            existing.add((kind, ref))
            made.append(fx)
        if calls:
            ctx.record_calls(s, user.id, calls)
        s.commit()
        return {"created": len(made), "skipped": skipped, "items": [fix_out(f) for f in made]}

    @app.get("/v1/stores/{store_id}/fixes/export.csv")
    def export_fixes(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        """Approved fixes as a spreadsheet to hand to whoever edits the store."""
        st = own_store(store_id, user, s)
        rows = list(s.scalars(select(Fix).where(Fix.store_id == st.id, Fix.status == "approved").order_by(Fix.kind, Fix.entity_ref)))
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["page", "field", "current", "new_value", "where_to_change", "fix_id"])
        for f in rows:
            cur = f.current.get("text") if "text" in f.current else str(f.current)
            w.writerow([f.entity_ref, fix_mod.KIND_FIELD[f.kind], cur, f.proposed.get("text", ""), f.proposed.get("where", ""), f.id])
        return Response(out.getvalue(), media_type="text/csv", headers={"content-disposition": f'attachment; filename="convertiq-fixes-{st.host}.csv"'})

    @app.get("/v1/stores/{store_id}/fixes")
    def list_fixes(store_id: str, status: str | None = None, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        q = select(Fix).where(Fix.store_id == st.id)
        if status:
            q = q.where(Fix.status == status)
        rows = list(s.scalars(q.order_by(Fix.created.desc()).limit(300)))
        hist: dict[str, list[Verification]] = {}
        for v in s.scalars(select(Verification).where(Verification.fix_id.in_([r.id for r in rows])).order_by(Verification.id)):
            hist.setdefault(v.fix_id, []).append(v)
        counts = dict(s.execute(select(Fix.status, func.count()).where(Fix.store_id == st.id).group_by(Fix.status)).all())
        return {"counts": counts, "items": [fix_out(f, hist.get(f.id, [])) for f in rows]}

    @app.post("/v1/stores/{store_id}/fixes/{fid}/edit")
    def edit_fix(store_id: str, fid: str, body: dict[str, Any], s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        f = _fix(s, st, fid)
        if f.status in ("applied", "verified"):
            raise HTTPException(409, "This fix is already applied. Draft a new one instead.")
        text = str(body.get("text", "")).strip()
        lo, hi = EDITABLE_LIMITS.get(f.kind, (1, 5000))
        if not text or (f.kind != "structured_data" and not lo <= len(text) <= hi):
            raise HTTPException(422, f"Text must be {lo} to {hi} characters.")
        f.proposed = {**f.proposed, "text": text}
        f.source, f.status, f.updated = "edited", "draft", now()
        s.commit()
        return fix_out(f)

    @app.post("/v1/stores/{store_id}/fixes/{fid}/status")
    def fix_status(store_id: str, fid: str, body: dict[str, Any], s=Depends(db), user: User = Depends(current_user)):
        """approved (a person accepts the draft), applied (the person made the change in the store), rejected (discard)."""
        st = own_store(store_id, user, s)
        f = _fix(s, st, fid)
        new = str(body.get("status", ""))
        allowed = {"approved": {"draft"}, "applied": {"approved"}, "rejected": {"draft", "approved", "needs_ai", "failed"}}
        if new not in allowed:
            raise HTTPException(422, "status must be approved, applied or rejected.")
        if f.status not in allowed[new]:
            raise HTTPException(409, f"A fix that is {f.status} cannot become {new}. Approve it before marking it applied.")
        if new == "approved" and not f.proposed.get("text"):
            raise HTTPException(409, "There is no text to approve.")
        f.status, f.updated = new, now()
        if new == "approved":
            f.approved_at = now()
        if new == "applied":
            f.applied_at = now()
        s.commit()
        return fix_out(f)

    @app.post("/v1/stores/{store_id}/fixes/{fid}/verify")
    def verify_one(store_id: str, fid: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        f = _fix(s, st, fid)
        if f.status not in ("applied", "verified", "failed"):
            raise HTTPException(409, "Only a fix marked as applied can be verified.")
        if not ctx.limiter.allow("verify:" + user.id, 60, 3600):
            raise HTTPException(429, "Too many checks this hour. Try again later.")
        out = verify_mod.verify_fix(ctx.SessionLocal, fid)
        s.expire_all()
        return {**out, "fix": fix_out(_fix(s, st, fid))}


    # ---------- monitoring: schedules, alerts ----------
    def sched_out(sc: Schedule | None) -> dict[str, Any]:
        if not sc:
            return {"enabled": False, "interval_hours": None, "next_run": None}
        return {"enabled": sc.enabled, "interval_hours": sc.interval_hours, "next_run": sc.next_run.isoformat(), "last_run_id": sc.last_run_id}

    @app.get("/v1/stores/{store_id}/schedule")
    def get_schedule(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        return sched_out(s.scalar(select(Schedule).where(Schedule.store_id == st.id)))

    @app.put("/v1/stores/{store_id}/schedule")
    def put_schedule(store_id: str, body: dict[str, Any], s=Depends(db), user: User = Depends(current_user)):
        """Read this store again every 24 hours or every week. The first read starts at the next worker check (within a minute)."""
        st = own_store(store_id, user, s)
        hours = body.get("interval_hours")
        enabled = bool(body.get("enabled", True))
        if enabled and hours not in (24, 168):
            raise HTTPException(422, "interval_hours must be 24 (daily) or 168 (weekly).")
        sc = s.scalar(select(Schedule).where(Schedule.store_id == st.id))
        if sc is None:
            sc = Schedule(id=new_id("sc"), store_id=st.id, interval_hours=hours or 168, enabled=enabled, next_run=now())
            s.add(sc)
        else:
            sc.enabled = enabled
            if hours in (24, 168) and hours != sc.interval_hours:
                sc.interval_hours = hours
        s.commit()
        return sched_out(sc)

    def alert_out(a: Alert) -> dict[str, Any]:
        return {"id": a.id, "store_id": a.store_id, "kind": a.kind, "severity": a.severity, "title": a.title, "detail": a.detail, "evidence": a.evidence, "read": a.read, "created": a.created.isoformat()}

    @app.get("/v1/alerts")
    def list_alerts(store_id: str | None = None, unread: bool = False, s=Depends(db), user: User = Depends(current_user)):
        ids = [x.id for x in s.scalars(select(Store).where(Store.user_id == user.id))]
        if store_id:
            own_store(store_id, user, s)
            ids = [store_id]
        q = select(Alert).where(Alert.store_id.in_(ids))
        if unread:
            q = q.where(Alert.read.is_(False))
        rows = list(s.scalars(q.order_by(Alert.created.desc()).limit(100)))
        return {"unread": sum(1 for a in rows if not a.read), "delivery": "in_app", "items": [alert_out(a) for a in rows]}

    @app.post("/v1/alerts/{alert_id}/read")
    def read_alert(alert_id: str, s=Depends(db), user: User = Depends(current_user)):
        a = s.get(Alert, alert_id)
        if not a:
            raise HTTPException(404, "Not found.")
        own_store(a.store_id, user, s)
        a.read = True
        s.commit()
        return alert_out(a)

    # ---------- competitors (public catalog facts, chosen and consented by the owner) ----------
    def comp_out(s, c: Competitor, mine: dict[str, Any] | None) -> dict[str, Any]:
        snaps = list(s.scalars(select(CompetitorSnapshot).where(CompetitorSnapshot.competitor_id == c.id).order_by(CompetitorSnapshot.id.desc()).limit(10)))
        last = next((x for x in snaps if x.status == "done"), None)
        d: dict[str, Any] = {"id": c.id, "url": c.url, "host": c.host, "consented_at": c.consented_at.isoformat(), "last_status": snaps[0].status if snaps else "pending", "last_read": snaps[0].created.isoformat() if snaps else None,
                             "stats": last.stats if last else None, "note": snaps[0].stats.get("note") if snaps and snaps[0].status != "done" else None, "history": [{"at": x.created.isoformat(), **{k: x.stats.get(k) for k in ("products", "price_median")}} for x in reversed(snaps) if x.status == "done"]}
        if last and mine:
            d["comparison"] = [{"metric": m, "label": lab, "kind": kind, "better": better, "yours": mine.get(m), "theirs": last.stats.get(m)} for m, lab, kind, better in monitor_mod.COMPARE_ROWS]
            d["gaps"] = monitor_mod.gaps(mine, last.stats, c.host)
            d["caveat"] = "Public catalog facts only. Different currencies, catalog sizes and how each store lists products make these numbers rough guides, not a ranking."
        return d

    @app.post("/v1/stores/{store_id}/competitors", status_code=201)
    def add_competitor(store_id: str, body: dict[str, Any], bg: BackgroundTasks, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        if body.get("consent") is not True:
            raise HTTPException(422, "Confirm that this is a public store and that you are allowed to compare its public prices and catalog.")
        from .safefetch import check_url, normalise_store_url
        try:
            url = check_url(normalise_store_url(str(body.get("url", ""))))
        except Exception as e:
            raise HTTPException(422, "That does not look like a public store address.") from e
        from urllib.parse import urlparse
        host = urlparse(url).netloc.lower().removeprefix("www.")
        if host == st.host.lower().removeprefix("www."):
            raise HTTPException(422, "That is your own store.")
        if s.scalar(select(func.count()).select_from(Competitor).where(Competitor.store_id == st.id)) >= 5:
            raise HTTPException(409, "You can compare against up to 5 stores.")
        if s.scalar(select(Competitor.id).where(Competitor.store_id == st.id, Competitor.host == host)):
            raise HTTPException(409, "Already added.")
        c = Competitor(id=new_id("cp"), store_id=st.id, url=url, host=host)
        s.add(c)
        s.commit()
        ctx.submit(bg, "competitor", {"competitor_id": c.id}, f"competitor:{c.id}:first")
        return comp_out(s, c, None)

    def suggestions_out(s, st: Store) -> dict[str, Any]:
        row = s.get(CompetitorSuggestion, st.id)
        taken = set(s.scalars(select(Competitor.host).where(Competitor.store_id == st.id)))
        sec = s.get(UserSecret, st.user_id)
        return {"items": [x for x in (row.items if row else []) if x["host"] not in taken], "searched": row.created.isoformat() if row else None, "dropped": row.dropped if row else None,
                "can_search": bool(sec and sec.llm_key_enc) or app.state.llm_override is not None,
                "caveat": ("These come from the AI model's own knowledge, because live web search was not available for your key. " if (row and (row.dropped or {}).get("mode") == "knowledge") else "Found by an AI web search. ")
                          + "Stores marked unchecked would not open from our server. Whether any of them truly competes with you is your call."}

    @app.get("/v1/stores/{store_id}/competitors/suggestions")
    def competitor_suggestions(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        return suggestions_out(s, own_store(store_id, user, s))

    @app.post("/v1/stores/{store_id}/competitors/discover")
    def discover_competitors(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        llm, calls = ctx.llm_for(s, user.id)
        if llm is None:
            raise HTTPException(409, "Finding competitors uses a web search by your Gemini model. Add your Gemini key in Settings, or add a store by its address.")
        if not ctx.limiter.allow("discover:" + user.id, 6, 3600):
            raise HTTPException(429, "You searched a few times already. Try again in a while.")
        run = readable_run(s, st.id)
        facts = ask_mod.store_facts(s, run.id) if run else {}
        types = [t for t, in s.execute(select(StoreProduct.product_type).where(StoreProduct.run_id == run.id, StoreProduct.product_type.is_not(None)).group_by(StoreProduct.product_type).order_by(func.count().desc()).limit(8))] if run else []
        taken = set(s.scalars(select(Competitor.host).where(Competitor.store_id == st.id)))
        try:
            items, dropped = discover_mod.find(llm, st.host, st.name or "", facts, [t for t in types if t], taken)
        except Exception as e:
            ctx.record_calls(s, user.id, calls)
            s.commit()
            raise HTTPException(502, f"The search did not finish ({discover_mod.reason_of(e)}). Check your Gemini key and quota in Settings, then try again.") from None
        ctx.record_calls(s, user.id, calls)
        row = s.get(CompetitorSuggestion, st.id)
        if row:
            row.items, row.dropped, row.created = items, dropped, now()
        else:
            s.add(CompetitorSuggestion(store_id=st.id, items=items, dropped=dropped))
        s.commit()
        return suggestions_out(s, st)

    def my_numbers(s, st) -> dict[str, Any] | None:
        run = readable_run(s, st.id)
        if not run:
            return None
        prods = list(s.scalars(select(StoreProduct).where(StoreProduct.run_id == run.id)))
        return monitor_mod.stats_of(prods)

    @app.get("/v1/stores/{store_id}/competitors")
    def list_competitors(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        mine = my_numbers(s, st)
        return {"yours": mine, "items": [comp_out(s, c, mine) for c in s.scalars(select(Competitor).where(Competitor.store_id == st.id).order_by(Competitor.created))]}

    @app.get("/v1/stores/{store_id}/benchmark")
    def price_benchmark(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        """Your prices next to the stores you compare with, from the public catalogs read at their last refresh."""
        st = own_store(store_id, user, s)
        run = readable_run(s, st.id)
        if not run:
            raise HTTPException(409, "Scan the store first.")
        mine = list(s.scalars(select(StoreProduct).where(StoreProduct.run_id == run.id)))
        comps = {c.host: list(s.scalars(select(CompetitorProduct).where(CompetitorProduct.competitor_id == c.id))) for c in s.scalars(select(Competitor).where(Competitor.store_id == st.id).order_by(Competitor.created))}
        return bench_mod.build(mine, comps)

    speed_cache: dict[str, tuple[float, dict[str, Any]]] = {}

    @app.get("/v1/stores/{store_id}/speed")
    def real_visitor_speed(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        """CrUX field data for the store and the stores it is compared with. Cached for 12 hours."""
        import time as _t
        from .config import get_settings
        st = own_store(store_id, user, s)
        key = get_settings().google_api_key
        if not key:
            return {"available": False, "note": "Real-visitor speed comes from Google's Chrome UX Report. Add a free Google API key (GOOGLE_API_KEY) on the server to turn it on."}
        hit = speed_cache.get(st.id)
        if hit and _t.time() - hit[0] < 12 * 3600:
            return hit[1]
        origins = {"you": st.url.rstrip("/")}
        origins.update({c.host: c.url.rstrip("/") for c in s.scalars(select(Competitor).where(Competitor.store_id == st.id).order_by(Competitor.created))})
        out = speed_mod.build(origins, key)
        speed_cache[st.id] = (_t.time(), out)
        return out

    @app.post("/v1/stores/{store_id}/competitors/{cid}/refresh", status_code=202)
    def refresh_competitor(store_id: str, cid: str, bg: BackgroundTasks, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        c = s.get(Competitor, cid)
        if not c or c.store_id != st.id:
            raise HTTPException(404, "Not found.")
        if not ctx.limiter.allow("competitor:" + user.id, 20, 3600):
            raise HTTPException(429, "Too many reads this hour. Try again later.")
        import time as _t
        ctx.submit(bg, "competitor", {"competitor_id": c.id}, f"competitor:{c.id}:{int(_t.time())}")
        return {"queued": True}

    @app.delete("/v1/stores/{store_id}/competitors/{cid}", status_code=204)
    def delete_competitor(store_id: str, cid: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        c = s.get(Competitor, cid)
        if not c or c.store_id != st.id:
            raise HTTPException(404, "Not found.")
        s.execute(CompetitorSnapshot.__table__.delete().where(CompetitorSnapshot.competitor_id == cid))
        s.delete(c)
        s.commit()

    # ---------- all stores side by side ----------
    @app.get("/v1/portfolio")
    def portfolio(s=Depends(db), user: User = Depends(current_user)):
        rows = []
        for st in s.scalars(select(Store).where(Store.user_id == user.id).order_by(Store.created.desc())):
            run = readable_run(s, st.id)
            scores = {m: sc for m, sc in s.execute(select(ScoreSnapshot.module, ScoreSnapshot.score).where(ScoreSnapshot.run_id == run.id)).all()} if run else {}
            ops = list(s.scalars(select(Opportunity).where(Opportunity.store_id == st.id, Opportunity.status == "open").order_by(Opportunity.priority.desc())))
            rows.append({"id": st.id, "name": st.name or st.host, "host": st.host, "platform": st.platform, "last_read": run.finished.isoformat() if run and run.finished else None, "scores": scores,
                         "open_opportunities": len(ops), "top_opportunity": ops[0].title if ops else None, "unread_alerts": s.scalar(select(func.count()).select_from(Alert).where(Alert.store_id == st.id, Alert.read.is_(False))) or 0})
        return {"stores": rows}

    # ---------- brand guidelines ----------
    @app.get("/v1/brand-guidelines")
    def get_guidelines(s=Depends(db), user: User = Depends(current_user)):
        g = s.get(BrandGuidelines, user.id)
        return {"text": g.text if g else ""}

    @app.put("/v1/brand-guidelines")
    def put_guidelines(body: dict[str, Any], s=Depends(db), user: User = Depends(current_user)):
        text = str(body.get("text", "")).strip()
        if len(text) > 1200:
            raise HTTPException(422, "Keep brand guidelines under 1200 characters.")
        g = s.get(BrandGuidelines, user.id)
        if g is None:
            s.add(BrandGuidelines(user_id=user.id, text=text))
        else:
            g.text, g.updated = text, now()
        s.commit()
        return {"text": text}

    # ---------- opportunity to experiment, and back to measured impact ----------
    @app.post("/v1/stores/{store_id}/opportunities/{oid}/experiment")
    def link_experiment(store_id: str, oid: str, body: dict[str, Any], s=Depends(db), user: User = Depends(current_user)):
        """Link an A/B experiment to an opportunity. When the experiment's verdict is ship, the impact becomes measured, with the experiment's own numbers."""
        from .db import Experiment
        st = own_store(store_id, user, s)
        o = _op(s, st, oid)
        ex = s.get(Experiment, str(body.get("experiment_id", "")))
        if not ex or ex.store_id != st.id:
            raise HTTPException(404, "Experiment not found on this store.")
        o.experiment_id = ex.id
        out = ctx.exp_out(s, ex)
        v = out.get("verdict")
        if v and v["decision"] == "ship" and v["numbers_verified"]:
            f = v["facts"]
            o.impact_kind = "measured"
            o.impact_label = (f"Measured in an A/B test: {referee_pct(f['rate_control'])} to {referee_pct(f['rate_variant'])} {ex.primary_event.replace('_', ' ')} rate "
                              f"(difference {referee_pct(f['abs_diff'])}, 95% interval {referee_pct(f['ci_low'])} to {referee_pct(f['ci_high'])}).")
            o.assumptions = []
        s.commit()
        d = op_out(o)
        d["experiment"] = {"id": ex.id, "name": ex.name, "status": ex.status, "decision": v["decision"] if v else None, "text": v["text"] if v else "No visitors yet."}
        return d

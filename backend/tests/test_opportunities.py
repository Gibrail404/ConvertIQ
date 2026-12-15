"""Phase 4: opportunities are ranked by a fixed formula, always carry evidence, work with the AI off, and the AI can never show a false claim."""
from sqlalchemy import delete, select

from convertiq import analysis, opportunities as O
from convertiq.db import Finding, Opportunity
from evals import diagnose_eval, planted
from evals.catalog_fixtures import serve_dynamic


def test_priority_formula_and_ordering():
    ops = O.build({"cat.no_price": 6, "cat.thin_description": 30, "seo.no_sitemap": 1}, {"product": 60, "page": 20, "site": 1, "conv_page": 0}, 0, 0)
    by = {o["key"]: o for o in ops}
    # prices: severity high (3), breadth 6/60 = 0.1, confidence 0.95, effort 1  -> 100 x 3 x 0.1 x 0.95 / 1
    assert by["prices"]["priority"] == round(100 * 3 * 0.1 * 0.95 / 1, 2)
    assert [o["priority"] for o in ops] == sorted((o["priority"] for o in ops), reverse=True)
    assert by["indexing"]["impact_label"] == "Affects the whole site" and by["prices"]["impact_label"] == "6 of 60 products (10%)"


def test_every_estimate_lists_its_assumptions_and_nothing_is_called_measured():
    ops = O.build({"seo.no_structured_data": 9, "cat.no_price": 3}, {"product": 40, "page": 30, "site": 1, "conv_page": 0}, 0, 0)
    for o in ops:
        assert o["impact_kind"] in ("observed", "estimated")
        assert o["assumptions"] if o["impact_kind"] == "estimated" else not o["assumptions"]


def test_diagnostician_guardrails():
    r = diagnose_eval.run()
    assert r["pass_rate"] == 1.0, [x for x in r["rows"] if not x["ok"]]


def test_api_ranked_list_evidence_status_and_explanations(client, user):
    url, stop = serve_dynamic(planted.handler)
    try:
        sid = client.post("/v1/stores", json={"url": url}, headers=user).json()["id"]
        assert client.get(f"/v1/stores/{sid}/opportunities", headers=user).json()["items"] == []
        client.post(f"/v1/stores/{sid}/crawl", headers=user)
        rec = client.get(f"/v1/stores/{sid}/opportunities?view=recommended", headers=user).json()["items"]
        assert 1 <= len(rec) <= 5 and [o["priority"] for o in rec] == sorted((o["priority"] for o in rec), reverse=True)
        allv = client.get(f"/v1/stores/{sid}/opportunities?view=all", headers=user).json()["items"]
        assert len(allv) >= len(rec) and all(o["evidence"]["examples"] or o["key"] == "indexing" or o["evidence"]["rules"] for o in allv)
        top = rec[0]
        assert top["impact_kind"] in ("observed", "estimated") and top["impact_label"]
        # AI off: rule-based explanation that cites evidence
        ex = client.post(f"/v1/stores/{sid}/opportunities/{top['id']}/diagnose", headers=user).json()
        assert ex["source"] == "rules" and ex["evidence_ids"]
        stored = {o["id"]: o for o in client.get(f"/v1/stores/{sid}/opportunities?view=all", headers=user).json()["items"]}
        assert stored[top["id"]]["explanation"]["source"] == "rules"          # the explanation is saved with the opportunity
        # AI on, but lying: the shown text is still the safe one
        client.app.state.llm_override = diagnose_eval.Script(diagnose_eval.reply(summary="Fixing this will increase sales by 40%.", evidence_ids=[999999]))
        lied = client.post(f"/v1/stores/{sid}/opportunities/{top['id']}/diagnose", headers=user).json()
        assert lied["source"] == "rules" and lied["problems"]
        # status survives a new analysis
        assert client.post(f"/v1/stores/{sid}/opportunities/{top['id']}/status", json={"status": "done"}, headers=user).json()["status"] == "done"
        client.post(f"/v1/stores/{sid}/analyze", headers=user)
        ver = client.get(f"/v1/stores/{sid}/opportunities?view=verification", headers=user).json()["items"]
        assert [o["id"] for o in ver] == [top["id"]] and "still finds it" in ver[0]["verification"]
        assert client.post(f"/v1/stores/{sid}/opportunities/{top['id']}/status", json={"status": "bogus"}, headers=user).status_code == 422
        assert client.get("/v1/opportunity-model").json()["ranking"].startswith("Fixed by this formula")
        other = client.post("/v1/auth/signup", json={"email": "w@example.com", "password": "password123", "name": "W"}).json()["token"]
        assert client.get(f"/v1/stores/{sid}/opportunities", headers={"Authorization": "Bearer " + other}).status_code == 404
    finally:
        stop()


def test_opportunity_is_resolved_when_findings_disappear_and_reopens_when_they_return(client, user):
    url, stop = serve_dynamic(planted.handler)
    try:
        sid = client.post("/v1/stores", json={"url": url}, headers=user).json()["id"]
        client.post(f"/v1/stores/{sid}/crawl", headers=user)
        sm = client.app.state.worker.sm
        with sm() as s:
            run_id = s.scalar(select(Finding.run_id).limit(1))
            n_before = len(list(s.scalars(select(Opportunity).where(Opportunity.key == "prices"))))
            s.execute(delete(Finding).where(Finding.rule_id.in_(["cat.no_price", "cat.price_outlier"])))
            s.commit()
        analysis.refresh_opportunities(sm, run_id, {"product": 20, "page": 23, "site": 1, "conv_page": 0, "collection": 1})
        with sm() as s:
            assert n_before == 1 and s.scalar(select(Opportunity.status).where(Opportunity.key == "prices")) == "resolved"
        client.post(f"/v1/stores/{sid}/analyze", headers=user)            # re-running the rules finds the missing price again
        with sm() as s:
            assert s.scalar(select(Opportunity.status).where(Opportunity.key == "prices")) == "open"
    finally:
        stop()

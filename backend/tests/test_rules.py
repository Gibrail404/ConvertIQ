"""Phase 2: rules produce evidence-backed findings, scores are reproducible, and the API shows them."""
import pytest

from convertiq import rules as R
from evals import planted, rules_eval
from evals.catalog_fixtures import serve_dynamic


def test_every_rule_has_documentation_and_a_weight():
    assert len(R.RULES) >= 40
    for r in R.RULES.values():
        assert r["title"] and r["why"] and 1 <= r["weight"] <= 20 and r["severity"] in ("high", "medium", "low") and r["version"] >= 1


def test_planted_defects_are_found_exactly():
    r = rules_eval.run()
    assert r["status"] == "done" and r["precision"] == 1.0 and r["recall"] == 1.0, [x for x in r["rows"] if x["missed"] or x["extra"]]
    assert r["scores_reproducible"] is True


def test_score_is_100_without_findings_and_falls_with_breadth():
    totals = {"product": 10, "page": 10, "site": 1, "conv_page": 0}
    clean, _ = R.score_module("catalog", {}, totals)
    some, _ = R.score_module("catalog", {"cat.no_price": 2}, totals)
    more, _ = R.score_module("catalog", {"cat.no_price": 8}, totals)
    assert clean == 100.0 and clean > some > more
    assert R.score_module("conversion", {}, totals, have_data=False)[0] is None


def test_rule_without_a_matching_entity_does_not_count():
    sc, _ = R.score_module("seo", {}, {"product": 5, "page": 0, "site": 1})
    assert sc == 100.0              # only site-level SEO rules apply when no page was fetched


def test_api_scores_findings_seo_and_rules(client, user):
    url, stop = serve_dynamic(planted.handler)
    try:
        st = client.post("/v1/stores", json={"url": url}, headers=user).json()
        assert client.get(f"/v1/stores/{st['id']}/overview", headers=user).json() == {"run_id": None}
        client.post(f"/v1/stores/{st['id']}/crawl", headers=user)
        ov = client.get(f"/v1/stores/{st['id']}/overview", headers=user).json()
        assert ov["run_id"] and ov["scores"]["catalog"]["score"] < 100 and ov["scores"]["seo"]["score"] < 100
        assert ov["weakest"] and ov["totals"]["product"] == 20 and len(ov["trend"]) == 1
        f = client.get(f"/v1/stores/{st['id']}/findings?module=catalog&rule=cat.no_price", headers=user).json()
        assert f["total"] == 1 and f["items"][0]["entity_ref"].endswith("/products/item-4") and f["items"][0]["evidence"]["price"] == 0.0 and f["items"][0]["why"]
        seo = client.get(f"/v1/stores/{st['id']}/seo", headers=user).json()
        assert sum(seo["page_status"].values()) == seo["pages_fetched"] and seo["page_status"]["critical"] >= 4
        assert {c["name"] for c in seo["categories"]} >= {"Titles", "Headings", "Structured data"}
        before = client.get(f"/v1/stores/{st['id']}/findings?limit=200", headers=user).json()["total"]
        assert client.post(f"/v1/stores/{st['id']}/analyze", headers=user).status_code == 200
        assert client.get(f"/v1/stores/{st['id']}/findings?limit=200", headers=user).json()["total"] == before       # re-running replaces, never duplicates
        assert len(client.get("/v1/rules").json()["rules"]) == len(R.RULES)
        other = client.post("/v1/auth/signup", json={"email": "z@example.com", "password": "password123", "name": "Z"}).json()["token"]
        assert client.get(f"/v1/stores/{st['id']}/findings", headers={"Authorization": "Bearer " + other}).status_code == 404
    finally:
        stop()

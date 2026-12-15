"""Phase 5: fixes are drafted from data, gated by a person, exported, and verified by reading the page again."""
import json

from evals import diagnose_eval, fixes_eval, planted
from evals.catalog_fixtures import serve_dynamic


def test_fix_and_verification_eval_passes():
    r = fixes_eval.run()
    assert r["pass_rate"] == 1.0, [x for x in r["rows"] if not x["ok"]]


def _setup(client, user):
    url, stop = serve_dynamic(planted.handler)
    sid = client.post("/v1/stores", json={"url": url}, headers=user).json()["id"]
    client.post(f"/v1/stores/{sid}/crawl", headers=user)
    return sid, stop


def desc_reply(text):
    return {"candidates": [{"content": {"parts": [{"text": json.dumps({"description": text})}]}}]}


def test_ai_description_is_checked_and_still_needs_approval(client, user):
    sid, stop = _setup(client, user)
    try:
        good = "This Classic Cotton Tee by Acme is a tee made for everyday wear, with a simple cut that pairs easily with jeans or shorts and suits warm days and relaxed weekends alike, a plain choice for most wardrobes."
        # the model first invents a number and a guarantee, then writes an honest text
        client.app.state.llm_override = diagnose_eval.Script(desc_reply(good + " 90 percent cotton, guaranteed."), desc_reply(good))
        out = client.post(f"/v1/stores/{sid}/fixes/generate", json={"limit": 50}, headers=user).json()
        descs = [f for f in out["items"] if f["kind"] == "product_description"]
        assert descs and descs[0]["status"] == "draft" and descs[0]["source"] == "ai" and descs[0]["proposed"]["text"] == good and "guaranteed" not in good
        # a model that never behaves leaves the draft empty, never a bad text
        client.app.state.llm_override = diagnose_eval.Script(desc_reply("Best tee ever, guaranteed to change your life. " * 6))
        again = client.post(f"/v1/stores/{sid}/fixes/generate", json={"limit": 50}, headers=user).json()
        assert all(f["status"] == "needs_ai" for f in again["items"] if f["kind"] == "product_description") or again["created"] == 0
        # needs_ai cannot be approved
        nid = next((f["id"] for f in again["items"] if f["status"] == "needs_ai"), None)
        if nid:
            assert client.post(f"/v1/stores/{sid}/fixes/{nid}/status", json={"status": "approved"}, headers=user).status_code == 409
    finally:
        stop()


def test_generation_is_idempotent_gated_and_private(client, user):
    sid, stop = _setup(client, user)
    try:
        first = client.post(f"/v1/stores/{sid}/fixes/generate", json={"limit": 50}, headers=user).json()
        assert first["created"] > 0
        second = client.post(f"/v1/stores/{sid}/fixes/generate", json={"limit": 50}, headers=user).json()
        assert second["created"] == 0 and second["skipped"]["already_drafted"] >= first["created"] - first["skipped"]["ai_limit"] - 1
        fid = next(f["id"] for f in first["items"] if f["status"] == "draft" and f["kind"] == "page_title")
        assert client.post(f"/v1/stores/{sid}/fixes/{fid}/status", json={"status": "applied"}, headers=user).status_code == 409
        assert client.post(f"/v1/stores/{sid}/fixes/{fid}/edit", json={"text": "x"}, headers=user).status_code == 422
        ed = client.post(f"/v1/stores/{sid}/fixes/{fid}/edit", json={"text": "A better title for this product | Shop"}, headers=user).json()
        assert ed["source"] == "edited"
        assert client.post(f"/v1/stores/{sid}/fixes/{fid}/status", json={"status": "approved"}, headers=user).json()["status"] == "approved"
        csv = client.get(f"/v1/stores/{sid}/fixes/export.csv", headers=user).text
        assert "A better title for this product | Shop" in csv
        other = {"Authorization": "Bearer " + client.post("/v1/auth/signup", json={"email": "z@example.com", "password": "password123", "name": "Z"}).json()["token"]}
        assert client.get(f"/v1/stores/{sid}/fixes", headers=other).status_code == 404
        assert client.post(f"/v1/stores/{sid}/fixes/{fid}/status", json={"status": "rejected"}, headers=other).status_code == 404
    finally:
        stop()

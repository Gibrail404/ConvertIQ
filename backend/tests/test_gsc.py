"""Search Console link: sign-in flow, ownership, and the read-only numbers. Google is never called; its answers are faked."""
from urllib.parse import parse_qs, urlparse

import pytest

from convertiq import auth, gsc
from convertiq.config import get_settings
from evals import planted
from evals.catalog_fixtures import serve_dynamic


@pytest.fixture()
def store(client, user):
    url, stop = serve_dynamic(planted.handler)
    try:
        yield client.post("/v1/stores", json={"url": url}, headers=user).json()["id"]
    finally:
        stop()


@pytest.fixture()
def google(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid"); monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "sec")
    monkeypatch.setattr(gsc, "exchange", lambda code: {"access_token": "at", "refresh_token": "rt-secret"})
    monkeypatch.setattr(gsc, "pick_site", lambda token, host: "sc-domain:" + host)
    monkeypatch.setattr(gsc, "access_token", lambda r: "at2" if r == "rt-secret" else (_ for _ in ()).throw(gsc.GscError("bad")))
    monkeypatch.setattr(gsc, "summary", lambda tok, site, days=28: {"days": days, "clicks": 120, "impressions": 4000, "ctr": 0.03, "position": 14.2, "queries": [], "pages": []})


def test_without_google_credentials_it_says_so(client, user, store, monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    assert client.get(f"/v1/stores/{store}/search", headers=user).json() == {"connected": False, "available": False}
    assert client.post(f"/v1/stores/{store}/search/connect", headers=user).status_code == 503


def test_connect_flow_stores_an_encrypted_read_only_link(client, user, store, google, monkeypatch):
    url = client.post(f"/v1/stores/{store}/search/connect", headers=user).json()["url"]
    q = parse_qs(urlparse(url).query)
    assert q["scope"] == [gsc.SCOPE] and "readonly" in q["scope"][0]
    stored = []
    real = auth.encrypt
    monkeypatch.setattr(auth, "encrypt", lambda t: stored.append(real(t)) or stored[-1] if t == "rt-secret" else real(t))
    r = client.get("/v1/google/callback", params={"code": "c", "state": q["state"][0]}, follow_redirects=False)
    assert r.status_code == 303 and "google=ok" in r.headers["location"]
    d = client.get(f"/v1/stores/{store}/search", headers=user).json()
    assert d["connected"] and d["summary"]["clicks"] == 120
    assert stored and all(v != "rt-secret" and auth.decrypt(v) == "rt-secret" for v in stored)   # only the encrypted form is saved
    assert client.delete(f"/v1/stores/{store}/search", headers=user).json() == {"ok": True}
    assert client.get(f"/v1/stores/{store}/search", headers=user).json()["connected"] is False


def test_a_forged_or_stale_state_connects_nothing(client, user, store, google):
    r = client.get("/v1/google/callback", params={"code": "c", "state": "forged"}, follow_redirects=False)
    assert r.status_code == 303 and "/setup" not in r.headers["location"]
    assert client.get(f"/v1/stores/{store}/search", headers=user).json()["connected"] is False

"""Google Search Console, read only. Gives real search clicks and queries without touching the store's theme.

Needs a Google Cloud OAuth client (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET). Without them the feature says so and nothing else changes.
"""
from __future__ import annotations

import datetime as dt
import json
import time
from urllib.parse import urlencode, urlparse

import httpx

from . import auth
from .config import get_settings

SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://searchconsole.googleapis.com/webmasters/v3"


class GscError(Exception):
    pass


def available() -> bool:
    c = get_settings()
    return bool(c.google_client_id and c.google_client_secret)


def redirect_uri() -> str:
    return get_settings().public_api_url + "/v1/google/callback"


def make_state(store_id: str, user_id: str) -> str:
    """A signed, expiring value so the callback knows which store and owner it is for."""
    return auth.encrypt(json.dumps({"s": store_id, "u": user_id, "t": int(time.time())}))


def read_state(state: str, max_age: int = 900) -> tuple[str, str] | None:
    raw = auth.decrypt(state)
    if not raw:
        return None
    try:
        d = json.loads(raw)
        return (d["s"], d["u"]) if time.time() - int(d["t"]) <= max_age else None
    except (ValueError, KeyError):
        return None


def auth_url(state: str) -> str:
    c = get_settings()
    q = {"client_id": c.google_client_id, "redirect_uri": redirect_uri(), "response_type": "code", "scope": SCOPE, "access_type": "offline", "prompt": "consent", "state": state}
    return AUTH_URL + "?" + urlencode(q)


def _post(data: dict) -> dict:
    try:
        r = httpx.post(TOKEN_URL, data=data, timeout=15)
    except httpx.HTTPError as e:
        raise GscError("Could not reach Google.") from e
    if r.status_code != 200:
        raise GscError("Google refused the sign-in. Try connecting again.")
    return r.json()


def exchange(code: str) -> dict:
    c = get_settings()
    return _post({"code": code, "client_id": c.google_client_id, "client_secret": c.google_client_secret, "redirect_uri": redirect_uri(), "grant_type": "authorization_code"})


def access_token(refresh_token: str) -> str:
    c = get_settings()
    return _post({"refresh_token": refresh_token, "client_id": c.google_client_id, "client_secret": c.google_client_secret, "grant_type": "refresh_token"})["access_token"]


def _get(token: str, path: str) -> dict:
    r = httpx.get(API + path, headers={"Authorization": "Bearer " + token}, timeout=15)
    if r.status_code != 200:
        raise GscError("Search Console did not answer.")
    return r.json()


def pick_site(token: str, host: str) -> str | None:
    """The property that matches this store: a domain property or the https/http prefix."""
    want = host.lower().removeprefix("www.")
    for e in _get(token, "/sites").get("siteEntry", []):
        u = e["siteUrl"]
        h = u.removeprefix("sc-domain:") if u.startswith("sc-domain:") else (urlparse(u).hostname or "")
        if h.lower().removeprefix("www.") == want:
            return u
    return None


def _query(token: str, site: str, body: dict) -> list[dict]:
    from urllib.parse import quote
    r = httpx.post(f"{API}/sites/{quote(site, safe='')}/searchAnalytics/query", json=body, headers={"Authorization": "Bearer " + token}, timeout=20)
    if r.status_code != 200:
        raise GscError("Search Console did not answer.")
    return r.json().get("rows", [])


def summary(token: str, site: str, days: int = 28) -> dict:
    end = dt.date.today() - dt.timedelta(days=2)       # the newest two days are not final
    start = end - dt.timedelta(days=days - 1)
    base = {"startDate": start.isoformat(), "endDate": end.isoformat()}
    total = _query(token, site, base)
    t = total[0] if total else {"clicks": 0, "impressions": 0, "ctr": 0, "position": 0}
    queries = _query(token, site, {**base, "dimensions": ["query"], "rowLimit": 8})
    pages = _query(token, site, {**base, "dimensions": ["page"], "rowLimit": 8})
    return {"days": days, "clicks": int(t["clicks"]), "impressions": int(t["impressions"]), "ctr": round(t["ctr"], 4), "position": round(t["position"], 1),
            "queries": [{"query": r["keys"][0], "clicks": int(r["clicks"]), "impressions": int(r["impressions"]), "position": round(r["position"], 1)} for r in queries],
            "pages": [{"page": r["keys"][0], "clicks": int(r["clicks"]), "impressions": int(r["impressions"])} for r in pages]}

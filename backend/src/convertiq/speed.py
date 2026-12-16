"""Real-visitor speed, from Google's public Chrome UX Report (CrUX): what actual Chrome users on phones experienced on a site over the last 28 days.

This is measured field data about the site, not our own lab test and not an estimate. Small sites often have too few visitors to appear in it; then we say so instead of guessing.
Needs a free Google API key on the server (GOOGLE_API_KEY, with the Chrome UX Report API enabled).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

import httpx

URL = "https://chromeuxreport.googleapis.com/v1/records:queryRecord"
# metric -> (label, good up to, poor above, unit)
METRICS = {"largest_contentful_paint": ("Main content appears (LCP)", 2500, 4000, "ms"), "interaction_to_next_paint": ("Reacts to a tap (INP)", 200, 500, "ms"),
           "cumulative_layout_shift": ("Page jumps while loading (CLS)", 0.1, 0.25, "")}


def rate(metric: str, v: float) -> str:
    _, good, poor, _ = METRICS[metric]
    return "good" if v <= good else "poor" if v > poor else "needs work"


def query(origin: str, key: str) -> dict[str, Any]:
    """One origin's phone data. {'found': False} when Google has no data for it."""
    r = httpx.post(URL, params={"key": key}, json={"origin": origin, "formFactor": "PHONE"}, timeout=20)
    if r.status_code == 404:
        return {"found": False}
    r.raise_for_status()
    rec = r.json().get("record", {})
    out: dict[str, Any] = {"found": True, "metrics": {}}
    for m in METRICS:
        v = ((rec.get("metrics") or {}).get(m) or {}).get("percentiles", {}).get("p75")
        if v is not None:
            v = float(v)
            out["metrics"][m] = {"p75": round(v, 3), "rating": rate(m, v)}
    p = rec.get("collectionPeriod") or {}
    if p.get("lastDate"):
        d = p["lastDate"]
        out["until"] = f"{d.get('year')}-{int(d.get('month', 1)):02d}-{int(d.get('day', 1)):02d}"
    return out


def build(origins: dict[str, str], key: str, fetch: Callable[[str, str], dict[str, Any]] = query) -> dict[str, Any]:
    """origins: label -> origin url. One call each, in parallel."""
    def one(item: tuple[str, str]) -> tuple[str, dict[str, Any]]:
        try:
            return item[0], fetch(item[1], key)
        except Exception as e:
            return item[0], {"found": False, "error": f"Google answered {getattr(getattr(e, 'response', None), 'status_code', 'with an error')}"}
    with ThreadPoolExecutor(max_workers=4) as ex:
        rows = dict(ex.map(one, origins.items()))
    return {"available": True, "rows": rows, "labels": {m: {"label": v[0], "good": v[1], "poor": v[2], "unit": v[3]} for m, v in METRICS.items()},
            "caveat": "Measured by real Chrome visitors on phones over the last 28 days (Google CrUX). Sites with few visitors have no data, and that says nothing about how fast they are."}

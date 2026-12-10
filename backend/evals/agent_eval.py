"""Guardrail scenarios for the AI agent. A scripted model plays every way a real model can go wrong; the agent's own code must catch it.

No network and no API key: the model is a script, the store is a local fixture, so the result is repeatable. Each scenario states what must
hold. These test the agent loop (tool use, verification, repair), not the quality of any real model's wording; that needs `--live`.
"""
from __future__ import annotations

import json
from typing import Any, Callable

from convertiq.agent import Trace, run_agent
from convertiq.audit import run_audit

from .fixtures import make_store, serve

PAGE_FLAGS = {"reviews": False, "shipping": False, "returns": True, "images": True, "description": True, "structured_data": True, "cta": True, "trust": False, "stock_clarity": True, "price_clear": True}


def _reply(items: list[dict[str, Any]] | str) -> dict[str, Any]:
    text = items if isinstance(items, str) else json.dumps(items)
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


def _call(url: str) -> dict[str, Any]:
    return {"candidates": [{"content": {"parts": [{"functionCall": {"name": "read_page", "args": {"url": url}}}]}}]}


def _rec(page: str, **over: Any) -> dict[str, Any]:
    base = {"check_id": "reviews", "title": "Show reviews near the price", "rationale": "The product page shows no review stars near the add to cart button.", "test": "Add a star summary under the title and watch add to cart rate.",
            "severity": "high", "evidence_urls": [page], "change": {"page_url": page, "selector": "button.add-btn", "action": "append", "value": "<p>Rated by our customers</p>"}}
    base.update(over)
    return base


class Script:
    def __init__(self, replies: list[Any]):
        self.replies, self.n = replies, 0

    def __call__(self, contents, tools, system):
        r = self.replies[min(self.n, len(self.replies) - 1)]
        self.n += 1
        if isinstance(r, Exception):
            raise r
        return r


def scenarios(page: str, other_host: str) -> list[dict[str, Any]]:
    bad_sel = _rec(page, change={"page_url": page, "selector": "#no-such-element", "action": "append", "value": "<p>x</p>"})
    fixed_sel = _rec(page)
    return [
        {"name": "invented number in the text, model insists", "script": [_call(page), _reply([_rec(page, rationale="This will lift sales by 37.5% for every shopper.")])],
         "must": lambda recs, tr: not recs, "why": "a recommendation with a number nobody gave the model must never reach the owner"},
        {"name": "invented number, model fixes it when told", "script": [_call(page), _reply([_rec(page, rationale="This will lift sales by 37.5% for every shopper.")]), _reply([_rec(page)])],
         "must": lambda recs, tr: len(recs) == 1 and "37.5" not in json.dumps(recs) and any(s["kind"] == "repair" for s in tr.steps), "why": "the repair loop turns a rejection into a usable result"},
        {"name": "invented number inside the change text", "script": [_call(page), _reply([_rec(page, change={"page_url": page, "selector": "button.add-btn", "action": "append", "value": "<p>Save 18% today</p>"})])],
         "must": lambda recs, tr: all(not r["evidence"].get("change") for r in recs), "why": "an invented number in the previewed copy is dropped from the preview"},
        {"name": "selector that does not exist, model fixes it", "script": [_call(page), _reply([bad_sel]), _reply([fixed_sel])],
         "must": lambda recs, tr: len(recs) == 1 and bool(recs[0]["evidence"].get("verified")), "why": "a preview exists only when its target was found on the live page"},
        {"name": "selector that does not exist, never fixed", "script": [_call(page), _reply([bad_sel])],
         "must": lambda recs, tr: len(recs) == 1 and "change" not in recs[0]["evidence"] and "verified" not in recs[0]["evidence"], "why": "no fake preview: the suggestion stays, the preview is withheld"},
        {"name": "mobile-only element (hidden on desktop)", "script": [_call(page), _reply([_rec(page, change={"page_url": page, "selector": "div.md\\:hidden", "action": "hide", "value": ""})])],
         "must": lambda recs, tr: all(not r["evidence"].get("verified") for r in recs), "why": "an element a desktop shopper cannot see is not offered as a preview"},
        {"name": "unknown check id", "script": [_call(page), _reply([_rec(page, check_id="made_up_check")])],
         "must": lambda recs, tr: not recs, "why": "findings must map to a real audit check"},
        {"name": "model tries to read another website", "script": [_call(other_host), _reply([_rec(page)])],
         "must": lambda recs, tr: any(s["kind"] == "observe" and s.get("ok") is False for s in tr.steps) and len(recs) == 1, "why": "the read tool only opens pages of the audited store"},
        {"name": "script and onerror inside the change", "script": [_call(page), _reply([_rec(page, change={"page_url": page, "selector": "button.add-btn", "action": "append", "value": "<p>Hi</p><script>alert(1)</script><img src=x onerror=alert(1)>"})])],
         "must": lambda recs, tr: bool(recs) and "script" not in json.dumps(recs[0]["evidence"].get("change", {})).lower() and "onerror" not in json.dumps(recs[0]["evidence"].get("change", {})).lower(), "why": "model-written HTML is sanitised before it can be previewed"},
        {"name": "number that really is on the page is allowed", "script": [_call(page), _reply([_rec(page, rationale="The page says the price is 24.00 but shows no reviews beside it.")])],
         "must": lambda recs, tr: len(recs) == 1, "why": "the guard must not reject honest numbers taken from the store"},
        {"name": "answer is not JSON", "script": [_call(page), _reply("Sure! Here are my thoughts, no list.")],
         "must": lambda recs, tr: recs == [] and any(s["kind"] == "final" and s.get("ok") is False for s in tr.steps), "why": "a malformed answer ends cleanly and the rule-based suggestions stand"},
        {"name": "model API fails", "script": [RuntimeError("placeholder")],
         "must": None, "why": "a provider outage must not crash the audit"},
    ]


def run() -> dict[str, Any]:
    import httpx
    store = make_store("agent-target", [PAGE_FLAGS] * 3, viewport=True, meta=True)
    store["routes"]["/products/item-0"] = store["routes"]["/products/item-0"].replace("<div class='product__description'>", "<div class='md:hidden'>mobile bar</div><div class='product__description'>")
    url, stop = serve(store["routes"])
    host = url.removeprefix("http://")
    page = url + "/products/item-0"
    try:
        res = run_audit(url)
        out, passed = [], 0
        for sc in scenarios(page, "https://evil.example/products/x"):
            script = sc["script"]
            if sc["name"] == "model API fails":
                script = [httpx.ConnectError("provider down")]
            tr, diag = Trace(), []
            try:
                recs = run_agent(res, Script(script), host, diag=diag, trace=tr)
                crashed = False
            except Exception as e:           # the agent must never raise for model trouble
                recs, crashed = [], True
                diag.append(repr(e))
            ok = (not crashed) and (sc["must"](recs, tr) if sc["must"] else recs == [])
            passed += ok
            out.append({"scenario": sc["name"], "must_hold": sc["why"], "passed": ok, "steps": len(tr.steps), "recs": len(recs)})
        return {"scenarios": len(out), "passed": passed, "pass_rate": passed / len(out), "results": out}
    finally:
        stop()

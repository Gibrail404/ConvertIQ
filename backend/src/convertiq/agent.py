"""Recommendation agent.

An LLM (Gemini, with function calling) reads the audit facts and may open product pages with a `read_page` tool,
then writes store-specific test recommendations. Rules it cannot break, enforced in code and not by the prompt:
  * it never computes figures: every number in its text must appear in the audit facts or in a page it opened (guard);
  * it can only read public pages through the SSRF-safe fetcher, and cannot change anything;
  * a recommendation that fails the guard twice is dropped; if the agent yields nothing usable, the rule-based ones are kept.
Recommendations stay `pending` until a person approves them.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
from typing import Any, Callable

import httpx
from bs4 import BeautifulSoup

from .preview import describe_change, pick, valid_change
from .referee import guard
from .safefetch import FetchError, fetch

LLM = Callable[[list[dict[str, Any]], list[dict[str, Any]], str], dict[str, Any]]   # (contents, tool_decls, system) -> raw Gemini response

SYSTEM = """You are a conversion-rate specialist reviewing one online store for its owner.
You are given facts from an automated audit. You may call read_page to look at a product page (only URLs from the audit's failing_urls or the same store).
Always call read_page on at least two of the failing_urls (or product urls if none fail) before answering. Write 3 to 5 recommendations ranked by likely impact. Never return an empty list: even a strong store has opportunities, so use what you saw on the pages (clarity of the add to cart area, trust and shipping information near the button, description depth, reviews, image gallery). Each must be specific to THIS store: name the page or element you saw, say what to change and why it should help shoppers.
Hard rules: never invent or calculate a number; use only numbers that appear in the facts or in the page text you read; no promised uplift percentages.
Reply with ONLY a JSON array. Each item: {"check_id": one of the check ids in the facts, "title": short imperative, "rationale": 2-3 sentences, "test": "one A/B test to run and the metric to watch", "severity": "high"|"medium"|"low", "evidence_urls": [urls you looked at],
 "change": {"page_url": "a product page you read", "selector": "CSS selector copied from the elements list of that page", "action": "text"|"html"|"hide"|"css"|"append", "value": "the new text or a small HTML snippet (no scripts)"}}
Every recommendation MUST include a change unless no suitable element exists in the elements lists you read: the change is what the owner previews with Before and After buttons and then A/B tests. Missing content (reviews, shipping, returns, trust badges) is added with action "append" on the add to cart button's container or the product title; wording changes use "text" on a button or heading. The change is the exact edit that would be previewed and A/B tested, so make it concrete (for example append a short shipping and returns note under the add to cart button). Use ONLY selectors you saw in read_page's elements list; if you cannot name one, omit "change". Do not put numbers in the change unless they appear in the facts or page text."""

TOOLS = [{"functionDeclarations": [{
    "name": "read_page",
    "description": "Read a public product or store page. Returns title, headings, price text, button labels and the first part of the visible text.",
    "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}}]}]


def quota_info(status: int, body: Any) -> dict[str, Any]:
    """What Google itself said about a failed call: a short reason, how long to wait, and whether a daily quota was hit."""
    err = (body or {}).get("error") if isinstance(body, dict) else None
    if not isinstance(err, dict):
        return {"reason": None, "retry_seconds": None, "daily": False}
    retry, daily = None, False
    for d in err.get("details") or []:
        if not isinstance(d, dict):
            continue
        m = re.fullmatch(r"(\d+(?:\.\d+)?)s", str(d.get("retryDelay", "")))
        if m:
            retry = int(float(m.group(1))) + 1
        for v in d.get("violations") or []:
            if "perday" in str(v.get("quotaId", "")).lower().replace("_", "").replace("-", ""):
                daily = True
    return {"reason": str(err.get("message", ""))[:200] or None, "retry_seconds": retry, "daily": daily}


def gemini_llm(api_key: str, model: str, fallback: str = "gemini-3.5-flash-lite", on_call: Callable[[dict[str, Any]], None] | None = None) -> LLM:
    """Gemini over REST. on_call receives, for every HTTP call, the real status, the real token counts Google reports, and any quota detail."""
    def call(contents, tools, system):
        for m in dict.fromkeys([model, fallback]):          # a retired or unavailable model falls back to the lite one
            r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                           headers={"x-goog-api-key": api_key, "content-type": "application/json"}, timeout=90,
                           json={"systemInstruction": {"parts": [{"text": system}]}, "contents": contents, **({"tools": tools} if tools else {}),
                                 "generationConfig": {"temperature": 0.3}})
            try:
                body = r.json()
            except ValueError:
                body = {}
            if on_call:
                u = (body.get("usageMetadata") or {}) if isinstance(body, dict) else {}
                on_call({"model": m, "status": r.status_code, "prompt_tokens": int(u.get("promptTokenCount") or 0), "output_tokens": int(u.get("candidatesTokenCount") or 0),
                         "total_tokens": int(u.get("totalTokenCount") or 0), **quota_info(r.status_code, body)})
            if r.status_code in (404, 400, 429, 503) and m != fallback:
                continue
            r.raise_for_status()
            return body
        r.raise_for_status()
        return body
    return call


def _selector(el) -> str:
    if el.get("id"):
        return f"#{el['id']}"
    cls = [c for c in (el.get("class") or []) if re.fullmatch(r"[A-Za-z][\w-]*", c)][:2]
    return el.name + "".join("." + c for c in cls)


def _elements(soup) -> list[dict[str, str]]:
    out, seen = [], set()
    for el in soup.select("h1, button, form, [class*=price], [class*=description], [class*=review], [class*=shipping], [type=submit]"):
        sel = _selector(el)
        if sel in seen or len(out) >= 24 or pick(soup, sel) is not el:     # only elements that show on desktop, and that the selector reaches first
            continue
        seen.add(sel)
        out.append({"selector": sel, "text": el.get_text(" ", strip=True)[:70]})
    return out


def read_page(url: str, store_host: str) -> dict[str, Any]:
    """Tool body. Same-store only, via the safe fetcher. Returns compact text plus the numbers found, so the guard can allow them."""
    from urllib.parse import urlparse
    if urlparse(url).netloc.removeprefix("www.") != store_host.removeprefix("www."):
        return {"error": "Only pages of this store can be read."}
    try:
        pg = fetch(url)
    except FetchError as e:
        return {"error": str(e)}
    soup = BeautifulSoup(pg.text, "lxml")
    for t in soup(["script", "style", "noscript", "svg"]):
        t.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ")).strip()
    return {"url": url, "elements": _elements(soup), "title": (soup.title.string or "").strip() if soup.title else "",
            "headings": [h.get_text(" ", strip=True)[:120] for h in soup.find_all(["h1", "h2"])][:8],
            "buttons": [b.get_text(" ", strip=True)[:60] for b in soup.find_all(["button"]) if b.get_text(strip=True)][:12],
            "text": text[:3000]}


def _facts_from_audit(res: dict[str, Any]) -> dict[str, Any]:
    nums: dict[str, Any] = {"score": res.get("score"), "pages_sampled": res.get("pages_sampled")}
    for c in res.get("checks", []):
        nums[f"{c['id']}_passed"], nums[f"{c['id']}_total"] = c["passed"], c["total"]
    nums.update({k: v for k, v in (res.get("catalog") or {}).items() if isinstance(v, (int, float))})
    return nums


def _summary(res: dict[str, Any]) -> str:
    rows = [{"check_id": c["id"], "title": c["title"], "passed": c["passed"], "total": c["total"], "status": c["status"], "failing_urls": c["failing_urls"]} for c in res.get("checks", []) if c["scope"] == "product"]
    site = [{"check_id": c["id"], "title": c["title"], "status": c["status"]} for c in res.get("checks", []) if c["scope"] == "site"]
    return json.dumps({"store": res.get("name"), "platform": res.get("platform_label"), "score": res.get("score"), "pages_sampled": res.get("pages_sampled"),
                       "catalog": res.get("catalog"), "product_checks": rows, "site_checks": site, "notes": res.get("notes")}, ensure_ascii=False)


def _json_array(text: str) -> list[dict[str, Any]]:
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return []
    return [d for d in data if isinstance(d, dict)]


class Trace:
    """Ordered record of what the agent did, shown to the owner as it happens and kept with the audit.
    Every step is something the code really did (a page read, a verification result): nothing here is decoration."""

    def __init__(self, sink: Callable[[dict[str, Any]], None] | None = None):
        self.steps: list[dict[str, Any]] = []
        self.sink = sink
        self._t0 = time.monotonic()

    def add(self, kind: str, text: str, **extra: Any) -> None:
        step = {"i": len(self.steps) + 1, "kind": kind, "text": text[:300], "t": round(time.monotonic() - self._t0, 1), **extra}
        self.steps.append(step)
        if self.sink:
            self.sink(step)


def _final_text(contents: list[dict[str, Any]], llm: LLM, facts: dict[str, Any], store_host: str, trace: Trace, max_turns: int) -> str:
    """One conversation turn of the agent: call the model, run the tools it asks for, repeat until it answers in text."""
    for _ in range(max_turns):
        out = llm(contents, TOOLS, SYSTEM)
        parts = (out.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
        calls = [p["functionCall"] for p in parts if "functionCall" in p]
        if not calls:
            return "".join(p.get("text", "") for p in parts)
        contents.append({"role": "model", "parts": parts})
        replies = []
        for fc in calls[:3]:
            url = str((fc.get("args") or {}).get("url", ""))
            trace.add("read", f"Reading {url.replace('https://', '').replace('http://', '')[:90]}", url=url)
            page = read_page(url, store_host) if fc.get("name") == "read_page" else {"error": "unknown tool"}
            if "error" in page:
                trace.add("observe", f"Blocked or failed: {page['error'][:120]}", ok=False)
            else:
                trace.add("observe", f"Saw {len(page['elements'])} selectable elements and {len(page['text'])} characters of text", ok=True)
            for n in re.findall(r"\d+(?:\.\d+)?", json.dumps(page)):
                facts.setdefault("page_" + n, float(n))
            replies.append({"functionResponse": {"name": fc.get("name"), "response": {"result": page}}})
        contents.append({"role": "user", "parts": replies})
    return ""


def _vet(item: dict[str, Any], valid_checks: set[str], facts: dict[str, Any], pages: dict[str, str]) -> tuple[dict[str, Any] | None, list[str]]:
    """Verify one proposed recommendation in code. Returns (recommendation or None, problems).
    Problems on the text drop the item; problems on the change keep the item but without a preview. Both are sent back to the model to fix."""
    problems: list[str] = []
    title, why, test = str(item.get("title", "")).strip(), str(item.get("rationale", "")).strip(), str(item.get("test", "")).strip()
    cid = item.get("check_id")
    if not (title and why and test) or cid not in valid_checks:
        return None, [f"missing title, rationale or test, or check_id {cid!r} is not one of the audit's check ids"]
    ok, bad = guard(" ".join([title, why, test]), facts)
    if not ok:
        return None, ["these numbers are not in the audit facts or in a page you read: " + ", ".join(bad) + ". Remove them or use only numbers you were given"]
    sev = item.get("severity") if item.get("severity") in ("high", "medium", "low") else "medium"
    urls = [u for u in item.get("evidence_urls", []) if isinstance(u, str)][:4]
    ev: dict[str, Any] = {"source": "agent", "examples": urls}
    ch = valid_change(item.get("change"))
    if item.get("change") and not ch:
        problems.append("the change is malformed: it needs a selector, an action (text, html, hide, css or append) and a value")
    if ch:
        if not ch["page_url"] or not ch["page_url"].startswith("http"):
            ch["page_url"] = urls[0] if urls else ""
        ok_g, bad_g = guard(ch.get("value", ""), facts)
        if not ok_g:
            problems.append("the change value has numbers that are not in the facts or pages: " + ", ".join(bad_g))
        elif not ch["page_url"]:
            problems.append("the change has no page_url")
        else:
            if ch["page_url"] not in pages:
                try:
                    pg = fetch(ch["page_url"])
                    pages[ch["page_url"]] = pg.text if pg.status == 200 else ""
                except FetchError:
                    pages[ch["page_url"]] = ""
            seen = describe_change(pages[ch["page_url"]], ch) if pages[ch["page_url"]] else None
            if seen is None:
                problems.append(f"selector {ch['selector'][:80]!r} reaches no visible element on {ch['page_url'][:80]}; copy a selector from read_page's elements list")
            else:
                ev["change"] = ch
                ev["verified"] = {**seen, "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    return {"check_id": cid, "title": title[:200], "rationale": why, "test": test, "severity": sev, "evidence": ev}, problems


def run_agent(res: dict[str, Any], llm: LLM, store_host: str, max_turns: int = 5, diag: list[str] | None = None,
              trace: Trace | None = None, max_repairs: int = 2) -> list[dict[str, Any]]:
    """Plan, read pages, draft, verify in code, and send every failure back to the model to fix (up to max_repairs rounds).
    Returns validated recommendations in the same shape as the rule-based ones, plus evidence.source = 'agent'. Raises nothing for model trouble: returns []."""
    diag = diag if diag is not None else []
    trace = trace or Trace()
    valid_checks = {c["id"] for c in res.get("checks", [])}
    facts = _facts_from_audit(res)
    failing = [c for c in res.get("checks", []) if c["scope"] == "product" and c["status"] != "pass"]
    trace.add("plan", f"The audit left {len(failing)} product checks to improve" + (": " + ", ".join(c["id"] for c in failing[:5]) if failing else "") + ". I will read the failing pages, then draft recommendations, then verify each one against the real page.")
    contents: list[dict[str, Any]] = [{"role": "user", "parts": [{"text": "Audit facts:\n" + _summary(res)}]}]
    pages: dict[str, str] = {}
    try:
        text = _final_text(contents, llm, facts, store_host, trace, max_turns)
        items = _json_array(text)
        diag.append(f"Model proposed {len(items)} items")
        trace.add("draft", f"The model proposed {len(items)} recommendation(s). Now verifying each one in code.", ok=bool(items))
        if not items:
            diag.append("Model returned no JSON list: " + text[:160].replace("\n", " "))
        accepted: dict[int, dict[str, Any]] = {}
        pending = list(enumerate(items[:5]))
        for rnd in range(max_repairs + 1):
            retry: list[tuple[int, dict[str, Any], list[str]]] = []
            for idx, item in pending:
                rec, probs = _vet(item, valid_checks, facts, pages)
                label = str(item.get("title", "untitled"))[:70]
                if rec is not None:
                    accepted[idx] = rec
                if not probs:
                    trace.add("check", f"Passed: {label}" + (" (preview verified on the live page)" if rec and rec["evidence"].get("verified") else ""), ok=True)
                else:
                    trace.add("check", f"Failed: {label}. {probs[0][:160]}", ok=False)
                    diag.append(f"Verification problem: {probs[0][:140]}")
                    retry.append((idx, item, probs))
            if not retry or rnd == max_repairs:
                break
            trace.add("repair", f"Sending {len(retry)} failed item(s) back to the model with the exact reasons (round {rnd + 1} of {max_repairs}).")
            contents.append({"role": "model", "parts": [{"text": text}]})
            contents.append({"role": "user", "parts": [{"text": "Verification found problems. Reply with ONLY a JSON array of corrected versions of just these items, same shape. Use only selectors from read_page's elements lists and only numbers from the facts or pages.\n" + "\n".join(f"- {str(i.get('title', ''))[:80]}: {'; '.join(p)}" for _, i, p in retry)}]})
            text = _final_text(contents, llm, facts, store_host, trace, max_turns)
            fixed = _json_array(text)
            pending = []
            for idx, item, _ in retry:         # match each correction to the item it fixes: same title, else same check id; an unmatched item keeps what it had
                title, cid = str(item.get("title", "")).strip().lower(), item.get("check_id")
                match = next((f for f in fixed if str(f.get("title", "")).strip().lower() == title), None) or next((f for f in fixed if f.get("check_id") == cid), None)
                if match is not None:
                    pending.append((idx, match))
        recs = [accepted[k] for k in sorted(accepted)]
    except httpx.HTTPStatusError as e:
        diag.append(f"Gemini HTTP {e.response.status_code}: {e.response.text[:200]}")
        trace.add("error", f"Gemini answered HTTP {e.response.status_code}. Keeping the rule-based suggestions.", ok=False)
        return []
    except (httpx.HTTPError, KeyError, ValueError) as e:
        diag.append(f"Agent error: {type(e).__name__}: {str(e)[:150]}")
        trace.add("error", f"Agent stopped: {type(e).__name__}. Keeping the rule-based suggestions.", ok=False)
        return []
    n_prev = sum(1 for r in recs if r["evidence"].get("verified"))
    trace.add("final", f"{len(recs)} recommendation(s) passed verification; {n_prev} have a preview checked against the live page. Nothing runs until you approve it.", ok=bool(recs))
    return recs


def check_gemini_key(key: str) -> tuple[bool, str]:
    """Ask Google for one model name. It costs nothing and proves the key is real, without sending any store data."""
    try:
        r = httpx.get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1", headers={"x-goog-api-key": key}, timeout=15)
    except httpx.HTTPError:
        return False, "Could not reach Google to check the key. Try again."
    if r.status_code == 200:
        return True, ""
    return False, "Google did not accept this key. Use a Gemini API key from Google AI Studio and check that it is active."


def gemini_live_check(key: str, model: str, fallback: str = "gemini-3.5-flash-lite") -> dict[str, Any]:
    """Live look at the key and model from Google: reachable, accepted, and the model's real per-request token limits. Free, sends no store data."""
    out: dict[str, Any] = {"ok": False, "status": 0, "model": model, "input_token_limit": None, "output_token_limit": None, "reason": None, "retry_seconds": None, "daily": False}
    for m in dict.fromkeys([model, fallback]):
        try:
            r = httpx.get(f"https://generativelanguage.googleapis.com/v1beta/models/{m}", headers={"x-goog-api-key": key}, timeout=15)
        except httpx.HTTPError:
            out["reason"] = "Could not reach Google. Try again."
            return out
        try:
            body = r.json()
        except ValueError:
            body = {}
        out["status"] = r.status_code
        if r.status_code == 200:
            return {**out, "ok": True, "model": m, "input_token_limit": body.get("inputTokenLimit"), "output_token_limit": body.get("outputTokenLimit")}
        out.update(quota_info(r.status_code, body))
        if r.status_code != 404:
            break
    out["reason"] = out["reason"] or "Google did not accept this key."
    return out

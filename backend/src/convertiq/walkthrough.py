"""The spoken tour of a scan. Built by code from stored opportunities, so the default costs no model tokens and no waiting.

Cost and latency rules (see docs/VOICE_COST_LATENCY.md):
  * the script is built from fixed sentence templates filled with stored numbers: 0 model calls, a few milliseconds;
  * it is stored under a hash of its inputs, so an unchanged scan returns the stored tour without rebuilding;
  * the optional wording pass is ONE call for the whole tour (never one per step), on the cheapest model, with a hard output cap,
    run in the background after the template tour is already playable, and cached by the same hash so it never repeats;
  * every line from the model is checked in code (numbers must be ours, no outcome promises, length cap); a line that fails keeps its template text;
  * spoken audio is the browser's own voice by default (free); neural audio is made only on request, per sentence, and cached by text hash.
"""
from __future__ import annotations

import hashlib
import json
import re
import struct
from typing import Any, Callable

from . import referee

LLM = Callable[[list[dict[str, Any]], Any, str], dict[str, Any]]
SCRIPT_VERSION = 1
MAX_STEPS = 5
MAX_LINE = 220
OUTCOME = re.compile(r"\b(will|would|should|can|could|expected to|likely to)\b[^.]{0,40}\b(increase|improve|boost|lift|grow|raise|drive|double)\b[^.]{0,40}\b(sales|revenue|conversion|conversions|traffic|orders)\b", re.I)

# key -> (page kind, element role to point at, sentence with {affected} {of_total} {pct}, why it matters)
STEP_TEMPLATES: dict[str, tuple[str, str, str, str]] = {
    "prices": ("product", "price", "{affected} of {of_total} products have no price here, so nobody can buy them.", "A product without a price cannot be bought."),
    "descriptions": ("product", "description", "{affected} of {of_total} products have a thin or missing description. Shoppers have little to go on.", "Short descriptions leave questions unanswered."),
    "images": ("product", "image", "{affected} of {of_total} products have fewer than three photos.", "Shoppers cannot touch the product, so photos do the work."),
    "titles": ("product", "title", "{affected} of {of_total} product names are too short, too long or repeated.", "Clear names help shoppers and search find the right item."),
    "brand_type": ("product", "title", "{affected} of {of_total} products are missing a brand or a type.", "Brand and type power filters and search."),
    "stock": ("collection", "collection", "{affected} of {of_total} products are sold out. The catalog looks empty to a visitor.", "Sold-out pages are dead ends."),
    "page_errors": ("site", "page", "{affected} pages fail or link to pages that do not exist.", "Broken pages lose visitors."),
    "titles_meta": ("site", "seo", "{affected} pages have a missing, repeated or badly sized page title or description.", "These are what search results show."),
    "headings": ("product", "title", "{affected} pages have no main heading or more than one.", "One clear heading tells shoppers and search what the page is."),
    "canonicals": ("site", "seo", "{affected} pages have a missing or wrong canonical link.", "It tells search which version of a page counts."),
    "indexing": ("site", "seo", "Search may not be able to find {affected} important pages.", "Pages that search cannot see cannot bring visitors."),
    "structured_data": ("product", "price", "{affected} of {of_total} product pages are missing product markup.", "Markup makes a page eligible for richer search results."),
    "conv_trust": ("product", "reviews", "{affected} of {of_total} product pages show no reviews, shipping or returns information.", "Shoppers look for proof and delivery terms before they buy."),
    "conv_content": ("product", "description", "{affected} of {of_total} product pages are thin on photos, price clarity or stock status.", "Unclear pages make shoppers hesitate."),
    "conv_cta": ("product", "button", "On {affected} of {of_total} product pages the add to cart button is hard to find.", "If the button is hard to find, fewer people add to cart."),
    "conv_site": ("site", "header", "Site-wide basics fail: {affected} of them, such as security or phone layout.", "Basics affect every visitor on every page."),
    "conv_policy": ("site", "trust", "Shipping and returns pages are missing.", "Shoppers want to know the terms before paying."),
    "collections": ("collection", "collection", "{affected} collections are empty, thin or mostly sold out.", "Visitors land there and find little to buy."),
    "collection_nav": ("collection", "filters", "{affected} large collections have no filters or sorting.", "Without filters shoppers scroll or leave."),
    "collection_mix": ("collection", "collection", "{affected} collections are lopsided in brand or price.", "Uneven collections hide good products."),
}
FALLBACK = ("site", "page", "{affected} of {of_total} items are affected.", "Open the priority for details.")


def slots(op: dict[str, Any]) -> dict[str, int]:
    a, t = int(op.get("affected") or 0), int(op.get("of_total") or 0)
    return {"affected": a, "of_total": t or a, "pct": round(100 * a / t) if t else 100}


def _line(tpl: str, op: dict[str, Any]) -> str:
    return tpl.format(**slots(op))


def numbers_for(op: dict[str, Any]) -> dict[str, Any]:
    """The facts a sentence about this opportunity may quote."""
    s = slots(op)
    return {"affected": s["affected"], "of_total": s["of_total"], "pct": s["pct"]}


def _page_for(op: dict[str, Any], kind: str, store_url: str) -> str:
    for e in (op.get("evidence") or {}).get("examples", []):
        ref = str(e.get("entity_ref") or "")
        if ref.startswith("http"):
            return ref
    return store_url


def opening_line(score: float | None, products: int, issues: int, tracked: dict[str, Any] | None) -> tuple[str, dict[str, Any]]:
    facts: dict[str, Any] = {"products": products, "issues": issues, "scale": 100}
    parts = []
    if score is not None:
        facts["score"] = round(score)
        parts.append(f"Your conversion score is {round(score)} out of 100.")
    parts.append(f"I read {products} products and found {issues} things worth fixing." if issues else f"I read {products} products and found nothing urgent.")
    if tracked:
        facts.update({k: v for k, v in tracked.items() if isinstance(v, (int, float))})
        parts.append(tracked["line"])
    else:
        parts.append("These come from the scan, not from your sales numbers.")
    return " ".join(parts), facts


def build_script(store_url: str, score: float | None, products: int, ops: list[dict[str, Any]], tracked: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Opening step plus up to MAX_STEPS-1 open opportunities, best priority first. Pure: same inputs, same script."""
    steps: list[dict[str, Any]] = []
    say, facts = opening_line(score, products, len(ops), tracked)
    steps.append({"n": 0, "key": "opening", "page_kind": "site", "page_url": store_url, "role": "header", "say": say, "why": "", "facts": facts, "template": say, "fix": None, "evidence": []})
    for op in sorted(ops, key=lambda o: -float(o.get("priority") or 0))[: MAX_STEPS - 1]:
        kind, role, tpl, why = STEP_TEMPLATES.get(op["key"], FALLBACK)
        text = _line(tpl, op)
        steps.append({"n": len(steps), "key": op["key"], "page_kind": kind, "page_url": _page_for(op, kind, store_url), "role": role, "say": text, "template": text, "why": why,
                      "facts": numbers_for(op), "fix": {"opportunity_id": op.get("id"), "title": op["title"], "effort": op.get("effort"), "severity": op.get("severity")},
                      "evidence": [str(r) for r in ((op.get("evidence") or {}).get("rules") or {})][:4]})
    return steps


def content_hash(steps: list[dict[str, Any]]) -> str:
    """Everything that would change a spoken word or a pointed-at page, and the script version. Not timestamps, not ids."""
    core = [{"k": s["key"], "t": s["template"], "u": s["page_url"], "r": s["role"]} for s in steps]
    return hashlib.sha256(json.dumps([SCRIPT_VERSION, core], sort_keys=True).encode()).hexdigest()


# ---------- optional wording pass: one call, checked line by line ----------
POLISH_SYSTEM = ("You rewrite short spoken lines for a store walkthrough so they sound natural. Reply with JSON only: {\"lines\": [str, ...]} with exactly one line per input, in order. "
                 "Keep every number exactly as given and add none. Under 30 words per line. Plain words. Do not promise sales, revenue, traffic or conversion gains. Do not add facts.")
MAX_OUTPUT_TOKENS = 320


def estimate_tokens(steps: list[dict[str, Any]]) -> dict[str, int]:
    """What the wording pass would cost, before spending anything: characters over four, plus the output cap."""
    prompt = len(POLISH_SYSTEM) + sum(len(s["template"]) + 12 for s in steps)
    return {"calls": 1, "prompt_tokens": prompt // 4, "output_tokens": min(MAX_OUTPUT_TOKENS, sum(len(s["template"]) for s in steps) // 4 + 20)}


def check_line(new: str, step: dict[str, Any]) -> list[str]:
    problems = []
    if not new or len(new) > MAX_LINE:
        problems.append("empty or too long")
    ok, bad = referee.guard(new, step["facts"])
    if not ok:
        problems.append(f"numbers not ours: {bad[:3]}")
    if OUTCOME.search(new):
        problems.append("promises an outcome")
    if "http" in new.lower():
        problems.append("contains a link")
    return problems


def polish(steps: list[dict[str, Any]], llm: LLM | None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Returns (steps, ai info). One model call for all steps. Each line is accepted or reverts to its template; a failed call changes nothing."""
    if llm is None or not steps:
        return steps, {"calls": 0, "accepted": 0, "rejected": 0}
    brief = [{"i": s["n"], "line": s["template"]} for s in steps]
    try:
        reply = llm([{"role": "user", "parts": [{"text": json.dumps(brief)}]}], None, POLISH_SYSTEM)
        text = (reply.get("candidates") or [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "") or ""
        m = re.search(r"\{.*\}", text, re.S)
        lines = json.loads(m.group(0)).get("lines") if m else None
    except Exception:
        return steps, {"calls": 1, "accepted": 0, "rejected": 0, "failed": True}
    if not isinstance(lines, list) or len(lines) != len(steps):
        return steps, {"calls": 1, "accepted": 0, "rejected": len(steps), "failed": True}
    u = reply.get("usageMetadata") or {}
    out, acc = [], 0
    for s, new in zip(steps, lines):
        new = str(new).strip()
        if not check_line(new, s):
            out.append({**s, "say": new}); acc += 1
        else:
            out.append(s)
    return out, {"calls": 1, "accepted": acc, "rejected": len(steps) - acc, "prompt_tokens": int(u.get("promptTokenCount") or 0), "output_tokens": int(u.get("candidatesTokenCount") or 0)}


# ---------- tracked numbers for the opening (only when real) ----------
MIN_VISITORS = 200


def tracked_line(cur: dict[str, int], prev: dict[str, int], days: int) -> dict[str, Any] | None:
    """cur/prev: {'visitors': n, 'carts': n}. Speaks only about a rate that has enough visitors in both windows."""
    if cur.get("visitors", 0) < MIN_VISITORS or prev.get("visitors", 0) < MIN_VISITORS:
        return None
    rc, rp = 100 * cur["carts"] / cur["visitors"], 100 * prev["carts"] / prev["visitors"]
    rc, rp = round(rc, 1), round(rp, 1)
    if rc == rp:
        return {"line": f"Add to cart rate held at {rc} percent over the last {days} days.", "rate_now": rc, "rate_before": rp, "days": days}
    word = "fell" if rc < rp else "rose"
    return {"line": f"Add to cart rate {word} from {rp} to {rc} percent over the last {days} days, measured by your tracking.", "rate_now": rc, "rate_before": rp, "days": days}


# ---------- audio helpers ----------
def tts_key(voice: str, text: str) -> str:
    return hashlib.sha256(f"{voice}\n{text}".encode()).hexdigest()


def pcm_to_wav(pcm: bytes, rate: int = 24000, channels: int = 1, bits: int = 16) -> bytes:
    return (b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, channels, rate, rate * channels * bits // 8, channels * bits // 8, bits)
            + b"data" + struct.pack("<I", len(pcm)) + pcm)

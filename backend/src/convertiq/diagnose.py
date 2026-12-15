"""Explain an opportunity from its evidence. The model writes; code checks every claim against the evidence before anything is shown.

Checks (all in code): valid JSON; at least one evidence id cited and every id belongs to this opportunity; every number in the text is a
fact we hold; no URL that is not in the evidence; no revenue or traffic outcome promised; nothing called measured or estimated unless the
opportunity's impact kind says so. Failures go back to the model with the reasons, twice at most, then the plain rule-based text is used.
With no model at all, the rule-based text is used from the start, so the product works with the AI off.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable

from . import referee

LLM = Callable[[list[dict[str, Any]], Any, str], dict[str, Any]]
OUTCOME = re.compile(r"\b(will|would|should|can|could|expected to|likely to)\b[^.]{0,40}\b(increase|improve|boost|lift|grow|raise|drive|double)\b[^.]{0,40}\b(sales|revenue|conversion|conversions|traffic|orders|profit)\b|(?:\b\d+%|\b\d+ percent)[^.]{0,30}\b(more|higher|lift|increase)\b[^.]{0,20}\b(sales|revenue|conversions?|traffic)\b", re.I)
URL = re.compile(r"https?://[^\s)\]>\"']+")
SYSTEM = ("You explain one store opportunity to a store owner. Use ONLY the facts and evidence given. Reply with JSON only: "
          '{"summary": str, "why_it_matters": str, "steps": [str, ...], "evidence_ids": [int or str, ...]}. '
          "evidence_ids must list the ids of the evidence items your explanation relies on. Do not write any number that is not in the facts. "
          "Do not promise sales, revenue, traffic or conversion gains. Do not call anything 'measured' or 'estimated' unless the impact kind says so. Keep it under 120 words.")


def facts_for(op: dict[str, Any]) -> dict[str, Any]:
    f: dict[str, Any] = {"affected": op["affected"], "of_total": op["of_total"], "priority": op["priority"], "effort": op["effort"], "confidence": op["confidence"]}
    if op["of_total"]:
        f["share_percent"] = round(100 * op["affected"] / op["of_total"])
    for i, n in enumerate(referee.NUM.findall(op.get("action", "") + " " + op.get("title", "") + " " + op.get("impact_label", ""))):
        f[f"template_{i}"] = float(n)                       # numbers that are part of the opportunity's own fixed wording
    for r, n in (op.get("evidence", {}).get("rules") or {}).items():
        f[f"rule_{r}"] = n
    for ex in op.get("evidence", {}).get("examples", []):
        for k, v in (ex.get("detail") or {}).items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                f[f"ex_{ex.get('finding_id')}_{k}"] = v
    return f


def allowed_ids(op: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out = {}
    for i, ex in enumerate(op.get("evidence", {}).get("examples", [])):
        out[str(ex["finding_id"]) if ex.get("finding_id") is not None else f"cluster-{i}"] = ex
    return out


def rule_based(op: dict[str, Any]) -> dict[str, Any]:
    steps = [op["action"]]
    ex = op.get("evidence", {}).get("examples", [])
    if ex:
        steps.append("Start with: " + ", ".join(e["entity_ref"] for e in ex[:3] if e.get("entity_ref")) + ".")
    return {"source": "rules", "summary": f"{op['title']}. {op['impact_label']}.", "why_it_matters": "ConvertIQ found this while reading the store's public pages and catalog. Each example below links to the evidence.",
            "steps": steps, "evidence_ids": [k for k in allowed_ids(op)][:4], "problems": []}


def check(out: dict[str, Any], op: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    ids = allowed_ids(op)
    text = " ".join([str(out.get("summary", "")), str(out.get("why_it_matters", ""))] + [str(x) for x in out.get("steps", [])])
    if not isinstance(out.get("steps"), list) or not out.get("summary"):
        problems.append("summary and steps are required")
    cited = [str(i) for i in (out.get("evidence_ids") or [])]
    if not cited:
        problems.append("cite at least one evidence id")
    bad_ids = [i for i in cited if i not in ids]
    if bad_ids:
        problems.append(f"evidence ids not part of this opportunity: {bad_ids}")
    ok, bad = referee.guard(URL.sub(" ", text), facts_for(op))     # URLs are checked separately, so their digits are not numeric claims
    if not ok:
        problems.append(f"numbers not found in the facts: {bad[:5]}")
    allowed_urls = {e.get("entity_ref") for e in ids.values()}
    stray = [u for u in URL.findall(text) if u.rstrip(".,;") not in allowed_urls]
    if stray:
        problems.append(f"URLs that are not evidence: {stray[:3]}")
    if OUTCOME.search(text):
        problems.append("promises a sales, revenue, traffic or conversion outcome, which ConvertIQ cannot know")
    low = text.lower()
    if op["impact_kind"] != "measured" and re.search(r"\bmeasured\b", low):
        problems.append("calls the impact measured, but it is not")
    if op["impact_kind"] == "observed" and re.search(r"\bestimat", low):
        problems.append("calls the impact an estimate, but it is an observed count")
    return problems


def diagnose(op: dict[str, Any], llm: LLM | None, max_repairs: int = 2) -> dict[str, Any]:
    if llm is None:
        return rule_based(op)
    ev = [{"id": k, "rule": v["rule_id"], "where": v["entity_ref"], "detail": v.get("detail")} for k, v in allowed_ids(op).items()]
    brief = {"opportunity": op["title"], "area": op["area"], "impact_kind": op["impact_kind"], "impact": op["impact_label"], "assumptions": op["assumptions"], "recommended_action": op["action"], "facts": facts_for(op), "evidence": ev}
    contents: list[dict[str, Any]] = [{"role": "user", "parts": [{"text": json.dumps(brief)}]}]
    last: list[str] = []
    for attempt in range(max_repairs + 1):
        try:
            reply = llm(contents, None, SYSTEM)
        except Exception:                                  # quota, network, bad key: show the rule-based text, never an error
            last = ["the model call failed"]
            break
        try:
            text = (reply.get("candidates") or [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "") or ""
            m = re.search(r"\{.*\}", text, re.S)
            out = json.loads(m.group(0)) if m else None
        except Exception:
            text, out = "", None
        if isinstance(out, dict):
            last = check(out, op)
            if not last:
                return {"source": "ai", "summary": str(out["summary"])[:600], "why_it_matters": str(out.get("why_it_matters", ""))[:600], "steps": [str(x)[:300] for x in out["steps"]][:6],
                        "evidence_ids": [str(i) for i in out["evidence_ids"]], "problems": [] if attempt == 0 else [f"Passed after {attempt} correction(s)."]}
        else:
            last = ["reply was not a JSON object"]
        contents += [{"role": "model", "parts": [{"text": text if isinstance(text, str) else ""}]}, {"role": "user", "parts": [{"text": "Rejected by the checks: " + "; ".join(last) + ". Rewrite it with only the given facts and evidence ids, as JSON."}]}]
    fb = rule_based(op)
    fb["problems"] = ["The AI explanation failed the checks, so the rule-based text is shown: " + "; ".join(last)[:300]]
    return fb

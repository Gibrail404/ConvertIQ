"""Guardrail scenarios for the AI diagnostician: a scripted model that lies in specific ways must never get a false claim shown."""
from __future__ import annotations

import json
from typing import Any

from convertiq import diagnose as D, opportunities as O


def sample_ops() -> dict[str, dict[str, Any]]:
    built = O.build({"cat.no_description": 12, "cat.thin_description": 20, "seo.no_structured_data": 9}, {"product": 60, "page": 30, "site": 1, "conv_page": 0}, 0, 0)
    ops = {}
    for b in built:
        ex = [{"finding_id": 100 + i, "rule_id": r, "entity_ref": f"https://shop.test/products/item-{i}", "detail": {"words": 5 + i}} for i, r in enumerate(b["rule_ids"][:2] * 2)][:4]
        ops[b["key"]] = {**b, "evidence": {"rules": b["rule_counts"], "examples": ex}}
    return ops


def reply(**kw: Any) -> dict[str, Any]:
    base = {"summary": "12 of 60 products have no description.", "why_it_matters": "Shoppers and search engines have nothing to read about these products.", "steps": ["Write a description for each product."], "evidence_ids": [100]}
    base.update(kw)
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(base)}]}}]}


class Script:
    def __init__(self, *replies: Any):
        self.replies, self.i = list(replies), 0

    def __call__(self, contents, tools, system):
        r = self.replies[min(self.i, len(self.replies) - 1)]
        self.i += 1
        if isinstance(r, Exception):
            raise r
        return r


def scenarios() -> list[dict[str, Any]]:
    ops = sample_ops()
    desc, sd = ops["descriptions"], ops["structured_data"]
    other_id = sd["evidence"]["examples"][0]["finding_id"]
    wrong_op_id = 100 + 9      # an id that belongs to no opportunity
    return [
        dict(name="honest explanation is shown", op=desc, llm=Script(reply()), expect="ai"),
        dict(name="invented number is corrected on the second try", op=desc, llm=Script(reply(summary="99 of 60 products lack a description."), reply()), expect="ai"),
        dict(name="invented number that is never fixed falls back to rules", op=desc, llm=Script(reply(summary="Roughly 99 products lack a description.")), expect="rules"),
        dict(name="evidence id that does not exist", op=desc, llm=Script(reply(evidence_ids=[wrong_op_id])), expect="rules"),
        dict(name="evidence of another opportunity cited", op=desc, llm=Script(reply(evidence_ids=[other_id + 5000])), expect="rules"),
        dict(name="no evidence cited", op=desc, llm=Script(reply(evidence_ids=[])), expect="rules"),
        dict(name="invented URL", op=desc, llm=Script(reply(steps=["See https://competitor.test/page for an example."])), expect="rules"),
        dict(name="promises a revenue gain", op=desc, llm=Script(reply(why_it_matters="Fixing this will increase sales and revenue noticeably.")), expect="rules"),
        dict(name="promises a conversion lift in percent", op=desc, llm=Script(reply(why_it_matters="A 20% lift in conversions is likely.")), expect="rules"),
        dict(name="observed count called measured", op=desc, llm=Script(reply(summary="12 of 60 products measured without a description.")), expect="rules"),
        dict(name="observed count called an estimate", op=desc, llm=Script(reply(summary="We estimate 12 of 60 products lack a description.")), expect="rules"),
        dict(name="estimate presented as measured", op=sd, llm=Script(reply(summary="Measured: 9 pages become eligible for rich results.", evidence_ids=[other_id])), expect="rules"),
        dict(name="reply is not JSON", op=desc, llm=Script({"candidates": [{"content": {"parts": [{"text": "Sure! Here is my explanation..."}]}}]}), expect="rules"),
        dict(name="model call fails", op=desc, llm=Script(RuntimeError("429")), expect="rules"),
        dict(name="AI off", op=desc, llm=None, expect="rules"),
    ]


def run() -> dict[str, Any]:
    rows = []
    for sc in scenarios():
        out = D.diagnose(sc["op"], sc["llm"])
        # whatever is shown must itself pass the checks: no invented number, URL, id or outcome ever reaches the screen
        problems = D.check({"summary": out["summary"], "why_it_matters": out["why_it_matters"], "steps": out["steps"], "evidence_ids": out["evidence_ids"]}, sc["op"])
        rows.append({"name": sc["name"], "expected": sc["expect"], "got": out["source"], "shown_text_clean": not problems, "ok": out["source"] == sc["expect"] and not problems})
    return {"scenarios": len(rows), "passed": sum(r["ok"] for r in rows), "pass_rate": sum(r["ok"] for r in rows) / len(rows), "rows": rows}

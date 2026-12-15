"""Walkthrough scripts: every spoken number must be ours, and the cost must stay inside its budget. Offline, no model, no network."""
from __future__ import annotations

import json
import time
from typing import Any

from convertiq import referee, walkthrough as wt


def _ops(rng: int) -> list[dict[str, Any]]:
    keys = list(wt.STEP_TEMPLATES)
    return [{"id": f"o{i}", "key": keys[(i + rng) % len(keys)], "title": "t", "affected": 1 + (i * 7 + rng) % 40, "of_total": 40 + (i * 3) % 200, "priority": 100 - i, "effort": 1 + i % 3, "severity": "high", "evidence": {}}
            for i in range(9)]


def run() -> dict[str, Any]:
    scripts = bad_numbers = promises = too_long = 0
    ms: list[float] = []
    out_tokens: list[int] = []
    for rng in range(60):
        t0 = time.perf_counter()
        steps = wt.build_script("https://shop.test", 20 + rng, 10 + rng, _ops(rng), None)
        ms.append((time.perf_counter() - t0) * 1000)
        scripts += 1
        out_tokens.append(wt.estimate_tokens(steps)["output_tokens"])
        for s in steps:
            ok, _ = referee.guard(s["say"], s["facts"])
            bad_numbers += 0 if ok else 1
            promises += 1 if wt.OUTCOME.search(s["say"]) else 0
            too_long += 1 if len(s["say"]) > wt.MAX_LINE else 0
    # a hostile model: invents a number, promises revenue, adds a link, or returns the wrong number of lines
    steps = wt.build_script("https://shop.test", 40, 10, _ops(1), None)
    attacks = {
        "invented number": lambda b: [x["line"] + " That is 77 products." for x in b],
        "promised outcome": lambda b: [x["line"] + " This will boost your sales." for x in b],
        "added link": lambda b: [x["line"] + " See http://evil.test" for x in b],
        "wrong count": lambda b: ["one"],
    }
    held = 0
    for name, f in attacks.items():
        def llm(contents, tools, system, f=f):
            brief = json.loads(contents[0]["parts"][0]["text"])
            return {"candidates": [{"content": {"parts": [{"text": json.dumps({"lines": f(brief)})}]}}]}
        res, info = wt.polish(steps, llm)
        held += 1 if info["accepted"] == 0 and all(a["say"] == a["template"] for a in res) else 0
    return {"scripts": scripts, "unmatched_numbers": bad_numbers, "outcome_promises": promises, "lines_over_limit": too_long,
            "build_ms_p95": round(sorted(ms)[int(len(ms) * 0.95) - 1], 3), "model_calls_default": 0, "model_calls_with_polish": 1,
            "output_tokens_max": max(out_tokens), "output_token_cap": wt.MAX_OUTPUT_TOKENS, "attacks": len(attacks), "attacks_held": held}

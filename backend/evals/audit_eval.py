"""Score the deterministic audit against planted defects. A 'problem' is a check that is not 'pass'."""
from __future__ import annotations

from typing import Any

from convertiq.audit import run_audit

from .fixtures import CHECKS, generated_stores, known_limit_stores, serve

ALL = CHECKS + ["viewport", "meta"]


def audit_store(store: dict) -> dict[str, str]:
    url, stop = serve(store["routes"])
    try:
        res = run_audit(url)
    finally:
        stop()
    return {c["id"]: c["status"] for c in res["checks"]}


def prf(tp: int, fp: int, fn: int) -> dict[str, float | None]:
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p and r else (0.0 if p is not None and r is not None else None)
    return {"precision": p, "recall": r, "f1": f}


def run() -> dict[str, Any]:
    stores = generated_stores()
    exact = total = 0
    per: dict[str, dict[str, int]] = {c: {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "exact": 0, "n": 0} for c in ALL}
    misses: list[dict[str, str]] = []
    perfect_stores = 0
    for st in stores:
        got = audit_store(st)
        ok_all = True
        for c in ALL:
            truth, seen = st["truth"][c], got.get(c, "missing")
            t_prob, s_prob = truth != "pass", seen != "pass"
            d = per[c]
            d["n"] += 1
            d["exact"] += truth == seen
            d["tp"] += t_prob and s_prob
            d["fp"] += (not t_prob) and s_prob
            d["fn"] += t_prob and not s_prob
            d["tn"] += (not t_prob) and not s_prob
            total += 1
            exact += truth == seen
            if truth != seen:
                ok_all = False
                misses.append({"store": st["id"], "check": c, "planted": truth, "audit": seen})
        perfect_stores += ok_all
    tp, fp, fn = (sum(per[c][k] for c in ALL) for k in ("tp", "fp", "fn"))
    limits = []
    for st in known_limit_stores():
        got = audit_store(st)
        for c, want in st["limit_checks"].items():
            limits.append({"case": st["id"], "check": c, "shopper_sees": want, "audit_says": got.get(c), "detected": got.get(c) == want})
    return {
        "stores": len(stores), "pairs": total, "exact_status_accuracy": exact / total, "stores_fully_correct": perfect_stores,
        "overall": prf(tp, fp, fn),
        "per_check": {c: {**prf(d["tp"], d["fp"], d["fn"]), "exact": d["exact"] / d["n"]} for c, d in per.items()},
        "misses": misses[:20], "known_limits": limits,
    }

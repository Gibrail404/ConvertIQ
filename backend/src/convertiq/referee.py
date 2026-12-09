"""Judge an A/B test. Every number comes from stats.py; the verdict text is a template filled from `facts`."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from . import stats


@dataclass
class Check:
    id: str
    status: str          # ok | warn | fail
    title: str
    detail: str


@dataclass
class Verdict:
    decision: str        # ship | keep_running | stop | no_effect | invalid_rerun | not_enough_data
    checks: list[Check]
    facts: dict[str, Any]
    text: str


def judge(n_c: int, x_c: int, n_v: int, x_v: int, *, planned_n_per_arm: int | None = None, rel_mde: float = 0.15,
          ratios: tuple[float, float] = (0.5, 0.5), segments: dict[str, tuple[int, int, int, int]] | None = None) -> Verdict:
    checks: list[Check] = []
    facts: dict[str, Any] = {"n_control": n_c, "n_variant": n_v, "conv_control": x_c, "conv_variant": x_v}
    if n_c < 1 or n_v < 1:
        return Verdict("not_enough_data", [Check("data", "warn", "Visitors in both groups", "One group has no visitors yet.")], facts, "There is no data in one of the groups yet, so there is nothing to judge.")
    rate_c, rate_v = x_c / n_c, x_v / n_v
    facts.update(rate_control=rate_c, rate_variant=rate_v)
    srm = stats.srm_check([n_c, n_v], list(ratios))
    facts["srm_p"] = srm.p_value
    checks.append(Check("srm", "fail" if srm.p_value < stats.SRM_FAIL_P else "warn" if srm.p_value < stats.SRM_WARN_P else "ok", "Traffic split matches the plan",
                        f"Visitors were split {n_c} to {n_v}; the chance of a split this uneven by luck is {srm.p_value:.4f}."))
    t = stats.two_proportion_test(x_c, n_c, x_v, n_v)
    facts.update(abs_diff=t.abs_diff, ci_low=t.ci_low, ci_high=t.ci_high, p_value=t.p_value)
    if rate_c > 0:
        facts["rel_lift"] = t.abs_diff / rate_c
    base = rate_c if rate_c > 0 else max(rate_v, 1e-4)
    need = stats.sample_size_per_arm(base, rel_mde) if 0 < base < 1 else None
    facts["needed_n_per_arm"] = planned_n_per_arm or need
    have = min(n_c, n_v)
    enough = (planned_n_per_arm or need or 0) <= have if (planned_n_per_arm or need) else False
    checks.append(Check("power", "ok" if enough else "warn", "Enough visitors to detect the planned change",
                        f"Each group has {have} visitors; about {facts['needed_n_per_arm']} per group are needed to detect a {rel_mde:.0%} relative change at this base rate."))
    if segments:
        rev = stats.segment_reversal(segments, t.abs_diff)
        checks.append(Check("segments", "warn" if rev else "ok", "Result agrees across segments", ("Opposite direction in: " + ", ".join(rev)) if rev else "No segment points the opposite way."))
        facts["reversed_segments"] = rev
    if srm.p_value < stats.SRM_FAIL_P:
        decision = "invalid_rerun"
    elif not enough:
        decision = "keep_running"
    elif t.p_value < 0.05 and t.abs_diff > 0:
        decision = "ship"
    elif t.p_value < 0.05 and t.abs_diff < 0:
        decision = "stop"
    else:
        decision = "no_effect"
    return Verdict(decision, checks, facts, narrate(decision, facts))


def pct(x: float, d: int = 2) -> str:
    return f"{x * 100:.{d}f}%"


def narrate(decision: str, f: dict[str, Any]) -> str:
    base = f"Control converted {pct(f['rate_control'])} of {f['n_control']} visitors; the variant converted {pct(f['rate_variant'])} of {f['n_variant']} visitors."
    if decision == "invalid_rerun":
        return base + f" The traffic split is off (chance of this by luck {f['srm_p']:.4f}), so the result cannot be trusted. Fix the assignment and rerun."
    ci = f"The 95% interval for the difference is {pct(f['ci_low'])} to {pct(f['ci_high'])} points, p = {f['p_value']:.3f}."
    if decision == "keep_running":
        return base + f" There are not yet enough visitors to judge this test: about {f['needed_n_per_arm']} per group are needed. " + ci + " Keep it running; do not stop early on a good-looking number."
    if decision == "ship":
        return base + " " + ci + " The variant is better and the test has enough data. It is reasonable to ship it."
    if decision == "stop":
        return base + " " + ci + " The variant is worse. Stop it."
    return base + " " + ci + " No difference was found with this much data. Keep the original."


NUM = re.compile(r"\d+(?:\.\d+)?")


def guard(text: str, facts: dict[str, Any]) -> tuple[bool, list[str]]:
    """Every number written in the text must be one of the facts, in a common form (as is, percent, points). Returns (ok, unmatched)."""
    allowed: set[str] = set()
    for v in facts.values():
        vals = v if isinstance(v, list) else [v]
        for x in vals:
            if isinstance(x, bool) or not isinstance(x, (int, float)):
                continue
            for d in range(0, 5):
                allowed.add(f"{x:.{d}f}")
                allowed.add(f"{x * 100:.{d}f}")
    bad = [m for m in NUM.findall(text) if m not in allowed and m.lstrip("0") not in allowed and m not in ("95", "1", "2", "3")]
    return (not bad, bad)

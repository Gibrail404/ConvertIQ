"""Deterministic variant bucketing: the same visitor always gets the same variant of the same experiment."""
from __future__ import annotations

import hashlib


def bucket(experiment_id: str, visitor: str, ratios: tuple[float, ...] = (0.5, 0.5)) -> int:
    h = int(hashlib.sha256(f"{experiment_id}:{visitor}".encode()).hexdigest()[:12], 16) / 16**12
    acc = 0.0
    for i, r in enumerate(ratios):
        acc += r
        if h < acc:
            return i
    return len(ratios) - 1


def variant_name(i: int) -> str:
    return "control" if i == 0 else "variant"

"""Planted duplicates (exact, near, variant) and hard negatives (same name, different model number), scored as pairs; the threshold is read off the curve."""
from __future__ import annotations

import random
import statistics
import time
from typing import Any

from convertiq import similarity as S

ADJ = ["soft", "heavy", "light", "rugged", "slim", "compact", "stretch", "woven", "knitted", "padded", "quilted", "ribbed", "washed", "brushed", "printed", "plain", "vintage", "modern", "urban", "coastal"]
MAT = ["cotton", "linen", "wool", "denim", "leather", "suede", "nylon", "fleece", "silk", "canvas", "bamboo", "hemp", "corduroy", "satin", "velvet"]
THING = ["jacket", "hoodie", "trousers", "backpack", "sneakers", "scarf", "blanket", "mug", "lamp", "wallet", "gloves", "beanie", "cushion", "apron", "tote", "shorts", "dress", "shirt", "socks", "belt"]
BRANDS = ["Acme", "Nordic", "Harbor", "Pebble", "Cedar", "Orbit"]
HYPE = ["premium", "classic", "new", "original"]


def base_title(rng: random.Random, model: bool = False) -> str:
    t = [rng.choice(ADJ), rng.choice(MAT), rng.choice(THING), rng.choice(ADJ).capitalize() + str(rng.randint(10, 99))[::-1][:0]]
    t = [w for w in t if w]
    t = [rng.choice(ADJ), rng.choice(MAT), rng.choice(THING), rng.choice(ADJ), rng.choice(["edition", "series", "line", "set", "range"]), rng.choice(MAT)]
    return " ".join(t[:rng.randint(4, 6)])


def build(seed: int = 3, n_base: int = 500, n_each: int = 40) -> tuple[list[S.Item], dict[tuple[int, int], str]]:
    rng = random.Random(seed)
    items: list[S.Item] = []
    truth: dict[tuple[int, int], str] = {}
    cores: list[frozenset[str]] = []

    def add(title: str, price: float, vendor: str, image: str) -> int:
        items.append(S.make_item(f"https://x.test/p/{len(items)}", title, price, vendor, image))
        return len(items) - 1
    bases: list[int] = []
    while len(bases) < n_base:
        t = base_title(rng)
        c = S.make_item("", t).core
        if any(S.jaccard(c, o) > 0.35 for o in cores):
            continue
        cores.append(c)
        bases.append(add(t, round(rng.uniform(10, 200), 2), rng.choice(BRANDS), f"https://cdn.x.test/img/{len(items)}.jpg"))
    pick = rng.sample(bases, n_each * 4)
    for b in pick[:n_each]:                                                           # exact: same title, price, brand
        o = items[b]; j = add(o.title, o.price, o.vendor.title(), o.image.replace("/img/", "/img2/").replace(".jpg", "_800x.jpg") if False else o.image)
        truth[(b, j)] = "exact"
    for b in pick[n_each:2 * n_each]:                                                 # near: reworded, small price change
        o = items[b]; w = o.title.split()
        k = rng.choice(["reorder", "hype", "drop", "drop2"])
        if k == "reorder": w = w[1:] + w[:1]
        elif k == "hype": w = [rng.choice(HYPE)] + w
        elif k == "drop2" and len(w) >= 5: w = w[:-2]
        elif len(w) > 4: w = w[:-1]
        else: w = w + ["unisex"]
        j = add(" ".join(w), round(o.price * (1 + rng.choice([-1, 1]) * rng.uniform(0.02, 0.04)), 2), o.vendor.title(), f"https://cdn.x.test/img/{len(items)}.jpg")
        truth[(b, j)] = "near"
    for b in pick[2 * n_each:3 * n_each]:                                             # variant: same product, colour or size
        o = items[b]
        j = add(o.title + " " + rng.choice(sorted(S.COLORS | S.SIZES)), o.price, o.vendor.title(), f"https://cdn.x.test/img/{len(items)}.jpg")
        truth[(b, j)] = "variant"
    for b in pick[3 * n_each:]:                                                       # hard negatives: same words, different model number and price
        o = items[b]
        a = add(o.title + " X200", o.price, o.vendor.title(), f"https://cdn.x.test/img/{len(items)}.jpg")
        c = add(o.title + " X300", round(o.price * 1.9, 2), o.vendor.title(), f"https://cdn.x.test/img/{len(items)}.jpg")
        # (b, a), (b, c) and (a, c) are not duplicates; nothing is recorded in truth
    for b in rng.sample([x for x in bases if x not in pick], n_each):                 # hard negatives: a related but different product (one word differs, price differs)
        o = items[b]; w = o.title.split(); w[rng.randrange(len(w))] = rng.choice(MAT + THING)
        add(" ".join(w), round(o.price * rng.uniform(1.2, 2.0), 2), o.vendor.title(), f"https://cdn.x.test/img/{len(items)}.jpg")
    return items, truth


def score_pairs(items, truth, near: float) -> dict[str, Any]:
    pred = {(i, j): k for i, j, k, _ in S.Index(items).pairs(near)}
    out: dict[str, Any] = {}
    for kind in ("exact", "near", "variant"):
        t = {p for p, k in truth.items() if k == kind}
        g = {p for p, k in pred.items() if k == kind}
        tp = len(t & g)
        out[kind] = {"planted": len(t), "predicted": len(g), "precision": tp / max(1, len(g)), "recall": tp / max(1, len(t))}
    dup_truth = set(truth)
    dup_pred = set(pred)
    out["any_duplicate"] = {"precision": len(dup_truth & dup_pred) / max(1, len(dup_pred)), "recall": len(dup_truth & dup_pred) / max(1, len(dup_truth))}
    return out


def run() -> dict[str, Any]:
    items, truth = build()
    curve = []
    for t in (0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9):
        r = score_pairs(items, truth, t)
        curve.append({"threshold": t, "near_precision": r["near"]["precision"], "near_recall": r["near"]["recall"]})
    ok = [c for c in curve if c["near_precision"] >= 0.95]
    chosen = max(ok, key=lambda c: (c["near_recall"], -c["threshold"]))["threshold"] if ok else None
    at_default = score_pairs(items, truth, S.NEAR_THRESHOLD)
    # speed: 50,000 products, search p95
    rng = random.Random(9)
    big = [S.make_item(f"u{i}", base_title(rng) + f" {i % 997}", rng.uniform(5, 300), rng.choice(BRANDS)) for i in range(50_000)]
    t0 = time.perf_counter(); idx = S.Index(big); build_s = time.perf_counter() - t0
    qs = [rng.choice(big).title for _ in range(300)]
    times = []
    for q in qs:
        a = time.perf_counter(); idx.search(q); times.append((time.perf_counter() - a) * 1000)
    times.sort()
    return {"products": len(items), "planted": len(truth), "negatives": 3 * 40, "curve": curve, "chosen_threshold": chosen, "default_threshold": S.NEAR_THRESHOLD, "at_default": at_default,
            "speed": {"products": 50_000, "index_build_s": round(build_s, 2), "search_p50_ms": round(statistics.median(times), 2), "search_p95_ms": round(times[int(len(times) * 0.95)], 2)}}

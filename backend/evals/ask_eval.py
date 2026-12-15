"""Ask router: how many everyday phrasings it places without a model, and how fast. Offline."""
from __future__ import annotations

import time
from typing import Any

from convertiq import ask

CASES: list[tuple[str, str | None]] = [
    ("which products are out of stock", "out_of_stock"), ("what's sold out right now", "out_of_stock"), ("list oos products", "out_of_stock"), ("anything unavailable", "out_of_stock"), ("how many products are sold out", "out_of_stock"),
    ("products with no price", "no_price"), ("which items are missing price", "no_price"), ("show products without a price", "no_price"),
    ("which products have thin descriptions", "thin_description"), ("short descriptions", "thin_description"), ("missing product descriptions", "thin_description"),
    ("products with few images", "few_images"), ("which items have no photos", "few_images"), ("missing pictures", "few_images"),
    ("what is my cheapest product", "cheapest"), ("lowest priced item", "cheapest"), ("most expensive product", "priciest"), ("what's the priciest thing I sell", "priciest"),
    ("how many products do I have", "count"), ("total products", "count"), ("what should I fix first", "priorities"), ("biggest problem in my store", "priorities"), ("where do I start", "priorities"),
    ("what is my score", "score"), ("how am I doing", "score"), ("any alerts", "alerts"), ("anything new", "alerts"), ("how are my sales", "traffic"), ("what is my add to cart rate", "traffic"),
    ("how do I fix thin descriptions", "fix_followup"), ("what can I do about out of stock products", "fix_followup"), ("which brands do I have", "brands"), ("how many collections", "collections"),
    ("hello", "help"), ("tell me about Classic Cotton Tee 1", "lookup"),
    ("why do shoppers leave at checkout", None), ("should I lower my prices to compete", None), ("what will make my homepage convert better", None), ("write me a poem", None),
]


def run() -> dict[str, Any]:
    right, ms = 0, []
    wrong: list[str] = []
    for q, want in CASES:
        t0 = time.perf_counter()
        got = ask.route(q)
        ms.append((time.perf_counter() - t0) * 1000)
        if (got[0] if got else None) == want:
            right += 1
        else:
            wrong.append(f"{q!r}: wanted {want}, got {got[0] if got else None}")
    routed = sum(1 for _, w in CASES if w)
    return {"cases": len(CASES), "correct": right, "routed_cases": routed, "open_cases": len(CASES) - routed, "route_ms_p95": round(sorted(ms)[int(len(ms) * 0.95) - 1], 3), "wrong": wrong}

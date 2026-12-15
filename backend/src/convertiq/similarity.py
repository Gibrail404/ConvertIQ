"""Find duplicate, near-duplicate and variant products from catalog text, price, brand and image, and search for similar products.

No embeddings and no external service: tokens, an inverted index and a few explicit signals. That is fast (50,000 products in memory),
explainable (every pair says why) and testable with planted duplicates. Embeddings can be added later behind the same functions
if the evals show text similarity missing real duplicates (see docs/adr/0002-similarity-without-embeddings.md).
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

NEAR_THRESHOLD = 0.8        # chosen from the precision/recall curve in evals/similarity_eval.py, not guessed
STOP = {"the", "a", "an", "and", "for", "with", "of", "in", "by", "to", "new", "sale", "premium", "classic", "original", "official", "best", "free", "shipping"}
COLORS = {"black", "white", "red", "blue", "green", "yellow", "pink", "purple", "orange", "grey", "gray", "brown", "beige", "navy", "silver", "gold", "cream", "olive", "teal", "maroon"}
SIZES = {"xs", "s", "m", "l", "xl", "xxl", "xxxl", "small", "medium", "large", "mini", "petite"}
MAX_POSTING_SCAN = 3000     # most products read per token when looking for candidates


def _stem(w: str) -> str:
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def tokens(title: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", title.lower())]


@dataclass
class Item:
    url: str
    title: str
    price: float | None = None
    vendor: str = ""
    image: str = ""
    toks: list[str] = field(default_factory=list)
    core: frozenset[str] = frozenset()
    full: frozenset[str] = frozenset()
    numeric: frozenset[str] = frozenset()
    norm: str = ""
    img_key: str = ""


def make_item(url: str, title: str, price: float | None = None, vendor: str | None = None, image: str | None = None) -> Item:
    t = tokens(title)
    full = frozenset(w for w in t if w not in STOP)
    core = frozenset(w for w in full if w not in COLORS and w not in SIZES)
    numeric = frozenset(w for w in core if any(ch.isdigit() for ch in w))
    img = re.sub(r"[?#].*$", "", (image or "")).rsplit("/", 1)[-1].lower()
    img = re.sub(r"_\d+x\d*(?=\.)|_(?:small|medium|large|grande|master)(?=\.)", "", img)       # strip CDN size suffixes
    return Item(url=url, title=title, price=price, vendor=(vendor or "").strip().lower(), image=image or "", toks=t, core=core, full=full, numeric=numeric, norm=" ".join(sorted(full)), img_key=img)


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def classify(a: Item, b: Item, near: float = NEAR_THRESHOLD) -> tuple[str, float] | None:
    """Decide whether two products are exact duplicates, variants of one product, near duplicates, or unrelated. Returns (kind, score) or None."""
    close_price = a.price is None or b.price is None or a.price <= 0 or b.price <= 0 or abs(a.price - b.price) / max(a.price, b.price) <= 0.01
    same_vendor = not a.vendor or not b.vendor or a.vendor == b.vendor
    if a.norm and a.norm == b.norm and same_vendor and close_price:
        return "exact", 1.0
    if a.img_key and a.img_key == b.img_key and jaccard(a.full, b.full) >= 0.8 and same_vendor:
        return "exact", 0.95
    jc = jaccard(a.core, b.core)
    if a.numeric != b.numeric:
        return None                                  # different model numbers (or one has one): similar names, different products
    if jc == 1.0 and a.full != b.full and same_vendor:
        return "variant", 1.0                        # same product, different colour or size
    score = jc
    if a.price and b.price and a.price > 0 and b.price > 0:
        ratio = max(a.price, b.price) / min(a.price, b.price)
        if ratio > 1.5:
            score *= 0.8
    if score >= near and same_vendor:
        return "near", round(score, 3)
    return None


class Index:
    """Inverted index over product tokens: candidates share rare tokens, then are scored with `classify`."""

    def __init__(self, items: list[Item]):
        self.items = items
        self.post: dict[str, list[int]] = defaultdict(list)
        for i, it in enumerate(items):
            for w in it.core | it.full:
                self.post[w].append(i)

    def candidates(self, it: Item, skip: int | None = None, rare: int = 4) -> dict[int, int]:
        """Products sharing at least two of this product's rarest tokens (one when it has very few). Using the rarest tokens keeps the
        work small on big catalogs while still finding duplicates, since duplicates share their distinctive words."""
        toks = sorted((w for w in (it.core | it.full) if w in self.post), key=lambda w: len(self.post[w]))[:rare]
        c: dict[int, int] = defaultdict(int)
        for w in toks:
            for j in self.post[w][:MAX_POSTING_SCAN]:
                if j != skip:
                    c[j] += 1
        need = 2 if len(toks) >= 3 else 1
        return {j: n for j, n in c.items() if n >= need}

    def pairs(self, near: float = NEAR_THRESHOLD) -> list[tuple[int, int, str, float]]:
        out = []
        for i, a in enumerate(self.items):
            for j in self.candidates(a, skip=i):
                if j > i:
                    r = classify(a, self.items[j], near)
                    if r:
                        out.append((i, j, r[0], r[1]))
        return out

    def search(self, title: str, k: int = 8, price: float | None = None, vendor: str | None = None, exclude_url: str = "") -> list[dict[str, Any]]:
        q = make_item("", title, price, vendor)
        scored = []
        for j, shared in self.candidates(q).items():
            b = self.items[j]
            if b.url == exclude_url:
                continue
            s = max(jaccard(q.core, b.core), jaccard(q.full, b.full))
            scored.append((s, j))
        scored.sort(reverse=True)
        return [{"url": self.items[j].url, "title": self.items[j].title, "price": self.items[j].price, "score": round(s, 3)} for s, j in scored[:k] if s > 0.2]


def clusters(items: list[Item], near: float = NEAR_THRESHOLD, max_size: int = 50) -> list[dict[str, Any]]:
    """Group products into clusters per kind (exact, variant, near) using the pair relation. Each cluster lists why its members belong together."""
    idx = Index(items)
    by_kind: dict[str, list[tuple[int, int, float]]] = defaultdict(list)
    for i, j, kind, s in idx.pairs(near):
        by_kind[kind].append((i, j, s))
    out = []
    for kind, pairs in by_kind.items():
        parent: dict[int, int] = {}

        def find(x: int) -> int:
            parent.setdefault(x, x)
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        for i, j, _ in pairs:
            parent[find(i)] = find(j)
        groups: dict[int, set[int]] = defaultdict(set)
        score: dict[int, float] = defaultdict(lambda: 1.0)
        for i, j, s in pairs:
            groups[find(i)].update((i, j))
            score[find(i)] = min(score[find(i)], s)
        for root, members in groups.items():
            ms = sorted(members)
            out.append({"kind": kind, "score": round(score[root], 3), "size": len(ms), "oversized": len(ms) > max_size,
                        "products": [{"url": items[m].url, "title": items[m].title, "price": items[m].price} for m in ms[:max_size]]})
    out.sort(key=lambda c: ({"exact": 0, "variant": 1, "near": 2}[c["kind"]], -c["size"]))
    return out


def signature(cluster: dict[str, Any]) -> str:
    import hashlib
    return hashlib.sha1("|".join(sorted(p["url"] for p in cluster["products"])).encode()).hexdigest()[:20]

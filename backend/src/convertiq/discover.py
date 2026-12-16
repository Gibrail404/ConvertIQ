"""Finding competitors for a store: the model searches the web, code checks what it names.

The model (the owner's own Gemini key, with Google Search grounding) proposes stores. Nothing it says is trusted: every address is checked in code
(a public home page that loads, a real storefront with product links, not a marketplace, not the owner's own store) before it is shown.
Suggestions are stored per store so opening the page costs nothing; "find again" is the only thing that spends a call.
"""
from __future__ import annotations

import html
import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable
from urllib.parse import urlparse

from . import platform as plat
from .safefetch import FetchError, check_url, fetch, normalise_store_url

LLM = Callable[[list[dict[str, Any]], Any, str], dict[str, Any]]
MAX_SHOWN = 8
MARKETPLACES = ("amazon.", "flipkart.", "myntra.", "ajio.", "meesho.", "nykaa.", "ebay.", "etsy.", "aliexpress.", "alibaba.", "walmart.", "target.", "snapdeal.", "jiomart.", "tatacliq.",
                "facebook.", "instagram.", "youtube.", "pinterest.", "linkedin.", "twitter.", "x.com", "wikipedia.", "reddit.", "google.", "shopify.com", "trustpilot.", "quora.", "medium.")

SYSTEM = ("You find direct competitors of an online store using web search. A direct competitor is another independent online store (a brand's own website) that sells similar products to the same kind of shoppers, "
          "in the same country or region when that is clear. Do not list marketplaces (Amazon, Flipkart, Myntra and the like), social networks, review or news sites, blogs, or the store itself. "
          "Reply with JSON only, no markdown: {\"competitors\": [{\"name\": str, \"url\": str, \"why\": str}]}. Up to 10. url is the store's home page. "
          "why is one short sentence naming what they sell that overlaps. Only list stores you actually found in search results.")


def brief(host: str, name: str, facts: dict[str, Any], types: list[str]) -> str:
    """What the model needs to know about the store, taken from the scan: no private data."""
    bits = [f"Store: {name or host} ({host})."]
    if types:
        bits.append("Product types it sells: " + ", ".join(types[:8]) + ".")
    brands = [b["brand"] for b in (facts.get("top_brands") or [])[:3]]
    if brands:
        bits.append("Brands in its catalog: " + ", ".join(brands) + ".")
    if facts.get("cheapest_price") is not None and facts.get("highest_price") is not None:
        bits.append(f"Prices run from {facts['cheapest_price']:g} to {facts['highest_price']:g}.")
    if facts.get("products"):
        bits.append(f"About {facts['products']} products.")
    return " ".join(bits) + " Find its direct competitors."


def parse(reply: dict[str, Any]) -> list[dict[str, str]]:
    text = (reply.get("candidates") or [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "") or ""
    for part in (reply.get("candidates") or [{}])[0].get("content", {}).get("parts", [])[1:]:
        text += part.get("text", "") or ""
    m = re.search(r"\{.*\}", text, re.S)
    try:
        rows = json.loads(m.group(0)).get("competitors") if m else None
    except ValueError:
        rows = None
    out = []
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and isinstance(r.get("url"), str):
            out.append({"name": str(r.get("name") or "")[:80], "url": r["url"].strip(), "why": str(r.get("why") or "")[:200]})
    return out


def host_of(url: str) -> str:
    return urlparse(url).netloc.lower().removeprefix("www.")


def verify(url: str) -> dict[str, Any] | None:
    """Is this a public storefront that loads? Returns its home address, platform and name, or None."""
    try:
        home = check_url(normalise_store_url(url))
        p = urlparse(home)
        home = f"{p.scheme}://{p.netloc}"
        pg = fetch(home)
    except (FetchError, Exception):
        return None
    if pg.status != 200 or len(pg.text) < 500:
        return None
    low = pg.text.lower()
    det = plat.detect(pg.text, pg.headers)
    sells = det.platform in ("shopify", "woocommerce", "bigcommerce", "magento", "prestashop", "vtex", "salesforce", "shoplazza", "shopline", "opencart") or bool(re.search(r"/products?/|add[- _]to[- _]cart|add to bag|\"@type\":\s*\"product\"", low))
    if not sells:
        return None
    t = re.search(r"<title[^>]*>(.*?)</title>", pg.text, re.I | re.S)
    return {"url": home, "platform": det.label if det.platform != "custom" else "", "title": re.sub(r"\s+", " ", html.unescape(t.group(1))).strip()[:90] if t else ""}


def find(llm: LLM, host: str, name: str, facts: dict[str, Any], types: list[str], taken: set[str], check: Callable[[str], dict[str, Any] | None] | None = None) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """One search call, then checks in parallel. Returns (verified suggestions, counts of what was dropped and why)."""
    reply = llm([{"role": "user", "parts": [{"text": brief(host, name, facts, types)}]}], [{"google_search": {}}], SYSTEM)
    cands = parse(reply)
    mine, seen, keep = host.lower().removeprefix("www."), set(), []
    drop = {"asked": len(cands), "marketplace_or_self": 0, "already_added": 0, "not_a_store": 0}
    for c in cands:
        try:
            h = host_of(normalise_store_url(c["url"]))
        except FetchError:
            h = ""
        if not h or h in seen:
            continue
        seen.add(h)
        if h == mine or h.endswith("." + mine) or any(m in h + "/" for m in MARKETPLACES):
            drop["marketplace_or_self"] += 1
        elif h in taken:
            drop["already_added"] += 1
        else:
            keep.append(c)
    with ThreadPoolExecutor(max_workers=4) as ex:
        checked = list(ex.map(lambda c: (check or verify)(c["url"]), keep[:12]))
    out = []
    for c, v in zip(keep, checked):
        if not v:
            drop["not_a_store"] += 1
            continue
        out.append({"url": v["url"], "host": host_of(v["url"]), "name": c["name"] or v["title"], "why": c["why"], "platform": v["platform"]})
        if len(out) >= MAX_SHOWN:
            break
    return out, drop


"""Propose fixes from real catalog data. Most are deterministic (no model); descriptions need the AI and pass strict checks.

ConvertIQ never changes a store. A fix is text or a snippet for a person to review, edit, approve and apply themselves.
"""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urldefrag, urlparse

from pydantic import BaseModel, Field, ValidationError

from . import diagnose as _d, referee

RULE_TO_KIND = {"seo.missing_title": "page_title", "seo.title_length": "page_title", "seo.missing_meta": "meta_description", "seo.meta_length": "meta_description", "seo.missing_h1": "h1",
                "seo.missing_canonical": "canonical", "seo.canonical_mismatch": "canonical", "seo.no_structured_data": "structured_data", "seo.structured_price_mismatch": "structured_data",
                "cat.no_description": "product_description", "cat.thin_description": "product_description"}
KIND_FIELD = {"page_title": "Page title", "meta_description": "Meta description", "h1": "Main heading (H1)", "canonical": "Canonical link", "structured_data": "Product structured data (JSON-LD)", "product_description": "Product description"}
WHERE = {
    "shopify": {"page_title": "Product page, Search engine listing, Page title", "meta_description": "Product page, Search engine listing, Meta description", "h1": "Theme code: the product title heading", "canonical": "Theme code: layout/theme.liquid (Shopify normally adds this itself)", "structured_data": "Theme code: product template, before </head> or in the product section", "product_description": "Product page, Description"},
    "woocommerce": {"page_title": "Product edit screen, SEO plugin, SEO title", "meta_description": "Product edit screen, SEO plugin, Meta description", "h1": "Theme template for single products", "canonical": "SEO plugin, Advanced, Canonical URL", "structured_data": "SEO plugin, schema settings, or the theme", "product_description": "Product edit screen, Description"},
    "other": {k: "In your CMS or theme where this is set" for k in KIND_FIELD},
}


def where_for(platform: str, kind: str) -> str:
    return (WHERE.get(platform) or WHERE["other"]).get(kind, "In your CMS or theme")


def _trim(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-|")
    return cut


def gen_title(title: str, vendor: str | None, store_name: str) -> str:
    base = title.strip()
    suffix = f" | {store_name}" if store_name else ""
    if len(base) + len(suffix) > 70:
        base = _trim(base, 70 - len(suffix))
    t = base + suffix
    if len(t) < 20 and vendor:
        t = _trim(f"{base} by {vendor}{suffix}", 70)
    return t


def gen_meta(title: str, vendor: str | None, price: float | None, currency: str | None, host: str) -> str:
    parts = [title.strip() + (f" by {vendor}" if vendor else "") + "."]
    if price:
        parts.append(f"Price {(currency + ' ') if currency else ''}{price:.2f}.")
    parts.append(f"Shop at {host}.")
    text = " ".join(parts)
    if len(text) < 50:
        text += " View details and options."
    return _trim(text, 170)


def self_url(url: str) -> str:
    u = urlparse(urldefrag(url)[0])
    return f"{u.scheme}://{u.netloc}{u.path}"


def gen_jsonld(p: dict[str, Any]) -> str:
    d: dict[str, Any] = {"@context": "https://schema.org", "@type": "Product", "name": p["title"], "url": self_url(p["url"])}
    if p.get("image"):
        d["image"] = p["image"]
    if p.get("vendor"):
        d["brand"] = {"@type": "Brand", "name": p["vendor"]}
    if p.get("price") is not None:
        offer: dict[str, Any] = {"@type": "Offer", "price": f"{p['price']:.2f}", "priceCurrency": p.get("currency") or "USD", "url": self_url(p["url"])}
        if p.get("in_stock") is not None:
            offer["availability"] = "https://schema.org/InStock" if p["in_stock"] else "https://schema.org/OutOfStock"
        d["offers"] = offer
    return '<script type="application/ld+json">' + json.dumps(d, ensure_ascii=False) + "</script>"


class DescriptionOut(BaseModel):
    description: str = Field(min_length=20, max_length=1200)


CLAIMS = re.compile(r"\b(best|#1|number one|guarantee[d]?|100%|cure[sd]?|award[- ]winning|free shipping|lifetime|certified|clinically|proven)\b", re.I)


def check_description(text: str, product: dict[str, Any]) -> list[str]:
    problems = []
    words = len(text.split())
    if not 30 <= words <= 120:
        problems.append(f"length must be 30 to 120 words (it has {words})")
    allowed = " ".join(str(x) for x in (product["title"], product.get("vendor") or "", product.get("product_type") or "", product.get("price") or ""))
    bad = [n for n in re.findall(r"\d+(?:\.\d+)?", text) if n not in re.findall(r"\d+(?:\.\d+)?", allowed)]
    if bad:
        problems.append(f"numbers that are not in the product data: {bad[:4]}")
    if CLAIMS.search(text):
        problems.append("contains a claim we cannot back (best, guarantee, free shipping, 100%, certified and similar)")
    if re.search(r"<[a-z/][^>]*>|https?://", text, re.I):
        problems.append("no HTML or links")
    keys = [w for w in re.findall(r"[a-z]{4,}", product["title"].lower())]
    if keys and not any(k in text.lower() for k in keys):
        problems.append("does not mention the product")
    return problems


def gen_description(product: dict[str, Any], llm: Any, guidelines: str = "") -> tuple[str | None, list[str]]:
    """AI-written description under strict checks. Returns (text, problems); text is None when no acceptable text was produced."""
    if llm is None:
        return None, ["Needs an AI key: descriptions are written by the model."]
    facts = {k: product.get(k) for k in ("title", "vendor", "product_type", "price", "currency") if product.get(k) is not None}
    sysmsg = ("Write a product description of 40 to 90 words for an online store. Use ONLY the facts given. Do not invent materials, sizes, features, numbers, awards or guarantees. "
              "No HTML, no links, no prices unless given. Reply with JSON: {\"description\": str}." + (f" Brand voice: {guidelines[:400]}" if guidelines else ""))
    contents = [{"role": "user", "parts": [{"text": json.dumps(facts)}]}]
    problems: list[str] = []
    for _ in range(2):
        try:
            reply = llm(contents, None, sysmsg)
            raw = (reply.get("candidates") or [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "") or ""
            m = re.search(r"\{.*\}", raw, re.S)
            out = DescriptionOut.model_validate(json.loads(m.group(0))) if m else None
        except (ValidationError, ValueError, Exception) as e:       # a failed or invalid model reply is a normal outcome here
            out, raw = None, ""
            problems = [f"the model reply could not be used ({type(e).__name__})"]
        if out is None and not problems:
            problems = ["the model did not return a usable description"]
        if out:
            problems = check_description(out.description, product)
            if not problems:
                return out.description.strip(), []
        contents += [{"role": "model", "parts": [{"text": raw}]}, {"role": "user", "parts": [{"text": "Rejected: " + "; ".join(problems) + ". Rewrite using only the given facts, as JSON."}]}]
    return None, problems

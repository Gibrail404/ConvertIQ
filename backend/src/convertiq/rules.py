"""Versioned rules that turn crawled store data into findings, and findings into scores.

Everything here is a pure function of data in, findings out: no network, no model. A finding always carries evidence (what we read),
and a score is always recomputable from findings plus entity counts (see `score_module`). Change a rule's meaning, bump its version.
"""
from __future__ import annotations

import re
import statistics
from collections import defaultdict
from typing import Any, Iterable
from urllib.parse import urlparse

SEVERITY_WEIGHT = {"high": 3, "medium": 2, "low": 1}

# id -> module, entity it counts, title, why it matters, weight (share of the module score), severity, version
RULES: dict[str, dict[str, Any]] = {}


def _r(rid: str, module: str, entity: str, title: str, why: str, weight: int, severity: str, version: int = 1) -> None:
    RULES[rid] = {"id": rid, "module": module, "entity": entity, "title": title, "why": why, "weight": weight, "severity": severity, "version": version}


# ---- catalog (entity: product) ----
_r("cat.no_description", "catalog", "product", "Product has no description", "Shoppers and search engines have nothing to read about the product.", 8, "high")
_r("cat.thin_description", "catalog", "product", "Description under 30 words", "Short descriptions rarely answer a buyer's questions or give search engines enough to rank.", 5, "medium")
_r("cat.no_image", "catalog", "product", "Product has no image", "Products without a picture almost never sell.", 8, "high")
_r("cat.few_images", "catalog", "product", "Fewer than 3 images", "Shoppers want several angles before buying.", 4, "medium")
_r("cat.no_price", "catalog", "product", "No readable price", "A product without a price cannot be bought or listed in shopping results.", 10, "high")
_r("cat.price_outlier", "catalog", "product", "Price far from the rest of the catalog", "A price more than 20 times above or below the median is often a data entry error.", 3, "low")
_r("cat.short_title", "catalog", "product", "Title under 15 characters", "Very short titles carry little searchable detail.", 3, "low")
_r("cat.long_title", "catalog", "product", "Title over 150 characters", "Overlong titles are cut off in search results and cards.", 3, "low")
_r("cat.duplicate_title", "catalog", "product", "Same title as another product", "Identical titles make products hard to tell apart in search and in the catalog.", 6, "medium")
_r("cat.missing_vendor", "catalog", "product", "No brand while most products have one", "Missing brand data weakens filters and structured data.", 2, "low")
_r("cat.missing_type", "catalog", "product", "No product type while most products have one", "Missing type data weakens filters and grouping.", 2, "low")
_r("cat.variant_overload", "catalog", "product", "More than 100 variants", "Very large variant lists are hard to browse and slow to load.", 2, "low")
_r("cat.mostly_sold_out", "catalog", "site", "Over 40% of products sold out", "A catalog that is mostly unavailable frustrates visitors and wastes search traffic.", 6, "medium")

# ---- SEO (entity: page, counted over fetched pages) ----
_r("seo.http_error", "seo", "page", "Page returns an error", "Pages listed in the sitemap that fail cannot be found or bought from.", 10, "high")
_r("seo.missing_title", "seo", "page", "Missing page title", "The title is the main line shown in search results.", 8, "high")
_r("seo.title_length", "seo", "page", "Title shorter than 20 or longer than 70 characters", "Short titles waste space; long ones are cut off in results.", 3, "low")
_r("seo.duplicate_title", "seo", "page", "Same title as another page", "Search engines cannot tell these pages apart.", 5, "medium")
_r("seo.missing_meta", "seo", "page", "Missing meta description", "Without it, search engines pick random text for the result snippet.", 4, "medium")
_r("seo.meta_length", "seo", "page", "Meta description shorter than 50 or longer than 170 characters", "Out-of-range descriptions are padded or cut off.", 2, "low")
_r("seo.duplicate_meta", "seo", "page", "Same meta description as another page", "Repeated snippets make results look identical.", 3, "low")
_r("seo.missing_h1", "seo", "page", "No H1 heading", "The H1 tells readers and search engines what the page is about.", 4, "medium")
_r("seo.multiple_h1", "seo", "page", "More than one H1 heading", "Several top headings blur the page's topic.", 2, "low")
_r("seo.missing_canonical", "seo", "page", "No canonical link", "Without it, duplicate URLs can split ranking.", 3, "low")
_r("seo.canonical_mismatch", "seo", "page", "Canonical points to another page", "The page asks search engines to rank a different URL instead.", 5, "medium")
_r("seo.noindex_commercial", "seo", "page", "Product or collection page blocked from search (noindex)", "These pages can never appear in search results.", 10, "high")
_r("seo.no_structured_data", "seo", "page", "Product page has no Product structured data", "Structured data enables price, stock and rating in search and shopping results.", 6, "medium")
_r("seo.structured_price_mismatch", "seo", "page", "Structured-data price differs from the catalog price", "Mismatched prices can get listings rejected and confuse buyers.", 8, "high")
_r("seo.broken_internal_link", "seo", "page", "Internal link leads to an error page", "Broken links lose visitors and waste crawl time.", 6, "medium")
_r("seo.no_sitemap", "seo", "site", "No sitemap found", "A sitemap helps search engines find every product and collection.", 6, "medium")
_r("seo.robots_blocks_catalog", "seo", "site", "robots.txt blocks parts of the catalog", "Blocked paths cannot be crawled by search engines either.", 5, "medium")

# ---- conversion (from the audit's page checks and public policy pages) ----
_r("conv.no_policy_pages", "conversion", "site", "No shipping or returns page found in the sitemap", "Buyers look for delivery and returns terms before paying.", 5, "medium")


_r("merch.empty_collection", "merch", "collection", "Collection has no products", "Shoppers who land here see nothing to buy.", 6, "high")
_r("merch.thin_collection", "merch", "collection", "Collection has fewer than 5 products", "Very small collections give little to browse and rarely rank.", 4, "medium")
_r("merch.mostly_sold_out", "merch", "collection", "More than half of the products are sold out", "Visitors see mostly unavailable items.", 5, "medium")
_r("merch.vendor_dominance", "merch", "collection", "One brand fills over 80% of the collection", "A collection dominated by one brand offers little choice.", 2, "low")
_r("merch.price_spread_wide", "merch", "collection", "Cheapest and priciest differ by more than 30 times", "Very wide price ranges make a collection hard to browse and compare.", 2, "low")
_r("merch.no_filters", "merch", "collection", "Large collection without filters", "Collections with many products need filters to be browsable.", 4, "medium")
_r("merch.no_sort", "merch", "collection", "Large collection without sorting", "Shoppers expect to sort big lists by price or popularity.", 2, "low")
_r("merch.over_placed", "merch", "product", "Product listed in more than 6 collections", "The same product repeated across many collections crowds out other products.", 2, "low")



def _register_conversion() -> None:
    from .audit import CHECKS, SITE_CHECKS      # the audit's checks are the conversion rules, so the two can never drift apart
    for cid, c in CHECKS.items():
        _r(f"conv.{cid}", "conversion", "page", c["title"] + " (missing)", c["why"], c["weight"] * 2, "high" if c["weight"] >= 3 else "medium")
    for cid, c in SITE_CHECKS.items():
        _r(f"conv.{cid}", "conversion", "site", c["title"] + " (failed)", "Basic site-level signal read from the home page.", c["weight"] * 2, "medium")


_register_conversion()


def norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def _f(rid: str, ref: str, etype: str | None = None, **evidence: Any) -> dict[str, Any]:
    r = RULES[rid]
    return {"module": r["module"], "rule_id": rid, "rule_version": r["version"], "entity_type": etype or r["entity"], "entity_ref": ref, "severity": r["severity"], "evidence": evidence}


def catalog_findings(products: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    prices = [p["price"] for p in products if p.get("price") and p["price"] > 0]
    med = statistics.median(prices) if len(prices) >= 10 else None
    n = len(products)
    have_vendor = sum(1 for p in products if p.get("vendor")) / n if n else 0
    have_type = sum(1 for p in products if p.get("product_type")) / n if n else 0
    titles: dict[str, list[str]] = defaultdict(list)
    for p in products:
        titles[norm_title(p["title"])].append(p["url"])
    for p in products:
        u, w, t = p["url"], p.get("description_words", 0), p.get("title", "")
        if w == 0:
            out.append(_f("cat.no_description", u, words=0))
        elif w < 30:
            out.append(_f("cat.thin_description", u, words=w))
        if p.get("images", 0) == 0:
            out.append(_f("cat.no_image", u, images=0))
        elif p["images"] < 3:
            out.append(_f("cat.few_images", u, images=p["images"]))
        if not p.get("price") or p["price"] <= 0:
            out.append(_f("cat.no_price", u, price=p.get("price")))
        elif med and (p["price"] > med * 20 or p["price"] < med / 20):
            out.append(_f("cat.price_outlier", u, price=p["price"], median=round(med, 2)))
        if 0 < len(t.strip()) < 15:
            out.append(_f("cat.short_title", u, title=t, length=len(t)))
        if len(t) > 150:
            out.append(_f("cat.long_title", u, length=len(t)))
        same = titles[norm_title(t)]
        if t.strip() and len(same) > 1:
            out.append(_f("cat.duplicate_title", u, title=t, also=[x for x in same if x != u][:3], copies=len(same)))
        if not p.get("vendor") and have_vendor >= 0.5:
            out.append(_f("cat.missing_vendor", u, share_with_brand=round(have_vendor, 2)))
        if not p.get("product_type") and have_type >= 0.5:
            out.append(_f("cat.missing_type", u, share_with_type=round(have_type, 2)))
        if p.get("variants", 1) > 100:
            out.append(_f("cat.variant_overload", u, variants=p["variants"]))
    known = [p["in_stock"] for p in products if p.get("in_stock") is not None]
    if len(known) >= 10 and sum(1 for x in known if not x) / len(known) > 0.4:
        out.append(_f("cat.mostly_sold_out", "site", sold_out_share=round(sum(1 for x in known if not x) / len(known), 2)))
    return out


def seo_findings(signals: list[dict[str, Any]], product_prices: dict[str, float], site: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    pages = [s for s in signals if s["type"] != "linked"]
    fetched = [s for s in pages if s["status"] == 200]
    titles: dict[str, list[str]] = defaultdict(list)
    metas: dict[str, list[str]] = defaultdict(list)
    for s in fetched:
        if s["title"].strip():
            titles[norm_title(s["title"])].append(s["url"])
        if s["meta"].strip():
            metas[norm_title(s["meta"])].append(s["url"])
    for s in pages:
        u = s["url"]
        if s["status"] in THROTTLED:
            continue                                   # the store asked us to slow down: that says nothing about the page, so no finding
        if s["status"] >= 400 or s["status"] == 0:
            out.append(_f("seo.http_error", u, status=s["status"]))
            continue
        if s["status"] != 200:
            continue
        t, m = s["title"].strip(), s["meta"].strip()
        if not t:
            out.append(_f("seo.missing_title", u))
        elif len(t) < 20 or len(t) > 70:
            out.append(_f("seo.title_length", u, length=len(t), title=t[:90]))
        if t and len(titles[norm_title(t)]) > 1:
            out.append(_f("seo.duplicate_title", u, title=t[:90], also=[x for x in titles[norm_title(t)] if x != u][:3]))
        if not m:
            out.append(_f("seo.missing_meta", u))
        elif len(m) < 50 or len(m) > 170:
            out.append(_f("seo.meta_length", u, length=len(m)))
        if m and len(metas[norm_title(m)]) > 1:
            out.append(_f("seo.duplicate_meta", u, also=[x for x in metas[norm_title(m)] if x != u][:3]))
        if s["h1"] == 0:
            out.append(_f("seo.missing_h1", u))
        elif s["h1"] > 1:
            out.append(_f("seo.multiple_h1", u, h1_count=s["h1"]))
        if not s["canonical"]:
            out.append(_f("seo.missing_canonical", u))
        else:
            a, b = urlparse(s["canonical"]), urlparse(u)
            if a.netloc.removeprefix("www.") != b.netloc.removeprefix("www.") or a.path.rstrip("/") != b.path.rstrip("/"):
                out.append(_f("seo.canonical_mismatch", u, canonical=s["canonical"]))
        if s["noindex"] and s["type"] in ("product", "collection"):
            out.append(_f("seo.noindex_commercial", u))
        if s["type"] == "product":
            if "Product" not in s["jsonld"]:
                out.append(_f("seo.no_structured_data", u))
            elif s.get("jsonld_price") is not None and product_prices.get(u) is not None and abs(s["jsonld_price"] - product_prices[u]) > 0.01:
                out.append(_f("seo.structured_price_mismatch", u, structured=s["jsonld_price"], catalog=product_prices[u]))
    for s in signals:
        if s["type"] == "linked" and s["status"] not in THROTTLED and (s["status"] >= 400 or s["status"] == 0):
            out.append(_f("seo.broken_internal_link", s["found_on"] or s["url"], broken=s["url"], status=s["status"]))
    if not site.get("sitemap_found"):
        out.append(_f("seo.no_sitemap", "site"))
    if site.get("skipped_by_robots"):
        out.append(_f("seo.robots_blocks_catalog", "site", paths_skipped=site["skipped_by_robots"]))
    return out


THROTTLED = {408, 425, 429, 502, 503, 504}      # "too many requests" or "try later": our reading was refused, the page is not proven broken


def conversion_findings(audit_checks: list[dict[str, Any]], policy_urls: list[str], have_sitemap: bool) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for c in audit_checks:
        rid = f"conv.{c['id']}"
        if rid not in RULES or c.get("pass_rate", 1) >= 1:
            continue
        if c["scope"] == "site":
            out.append(_f(rid, "site", "site", affected=1, of=1))
        else:
            for u in (c.get("failing_urls") or [])[:4]:
                out.append(_f(rid, u, "page", affected=c["total"] - c["passed"], of=c["total"], pass_rate=c["pass_rate"]))
    if have_sitemap and not any(re.search(r"ship|return|refund|deliver|exchange", u, re.I) for u in policy_urls):
        out.append(_f("conv.no_policy_pages", "site"))
    return out


def totals_for(products: int, signals: list[dict[str, Any]], pages_sampled: int) -> dict[str, int]:
    pages = [s for s in signals if s["type"] != "linked"]
    return {"product": products, "page": len(pages), "site": 1, "conv_page": pages_sampled}


def score_module(module: str, counts: dict[str, int], totals: dict[str, int], have_data: bool = True) -> tuple[float | None, dict[str, Any]]:
    """score = 100 x (1 - penalty / maximum). penalty = sum over rules of weight x share of entities affected; maximum = sum of weights of the module's rules that apply.
    `counts` maps rule id -> number of entities affected. Returns (score or None, per-rule detail), enough to explain and recompute."""
    if not have_data:
        return None, {}
    rules = [r for r in RULES.values() if r["module"] == module and ((r["entity"] == "site") or totals.get(("conv_page" if (module == "conversion" and r["entity"] == "page") else r["entity"]), 0) > 0)]
    if not rules:
        return None, {}
    maxi = sum(r["weight"] for r in rules)
    detail, pen = {}, 0.0
    for r in rules:
        denom = 1 if r["entity"] == "site" else totals.get("conv_page" if module == "conversion" else r["entity"], 0)
        affected = counts.get(r["id"], 0)
        share = min(1.0, affected / denom) if denom else 0.0
        p = r["weight"] * share
        pen += p
        if affected:
            detail[r["id"]] = {"affected": affected, "of": denom, "share": round(share, 4), "penalty": round(p, 3), "weight": r["weight"], "version": r["version"]}
    return round(100 * (1 - min(1.0, pen / maxi)), 1), detail


def overall(scores: dict[str, float | None]) -> float | None:
    w = {"catalog": 0.30, "seo": 0.30, "conversion": 0.25, "merch": 0.15}
    have = {m: s for m, s in scores.items() if s is not None and m in w}
    if not have:
        return None
    tot = sum(w[m] for m in have)
    return round(sum(s * w[m] for m, s in have.items()) / tot, 1)


def count_by_rule(findings: Iterable[dict[str, Any]]) -> dict[str, int]:
    """Entities affected per rule. A finding may carry its own `affected` count (the audit lists only a few example pages)."""
    seen: dict[str, set[str]] = defaultdict(set)
    declared: dict[str, int] = {}
    for f in findings:
        seen[f["rule_id"]].add(f["entity_ref"])
        if "affected" in f["evidence"]:
            declared[f["rule_id"]] = max(declared.get(f["rule_id"], 0), int(f["evidence"]["affected"]))
    return {k: max(len(v), declared.get(k, 0)) for k, v in seen.items()}


def page_health(findings: list[dict[str, Any]], pages: list[str]) -> dict[str, int]:
    """Critical = any high finding on the page, warning = medium, info = low, healthy = nothing. Only SEO findings on pages."""
    worst: dict[str, int] = {}
    order = {"high": 3, "medium": 2, "low": 1}
    for f in findings:
        if f["module"] == "seo" and f["entity_type"] == "page":
            worst[f["entity_ref"]] = max(worst.get(f["entity_ref"], 0), order[f["severity"]])
    out = {"critical": 0, "warning": 0, "info": 0, "healthy": 0}
    for u in pages:
        out[{3: "critical", 2: "warning", 1: "info", 0: "healthy"}[worst.get(u, 0)]] += 1
    return out

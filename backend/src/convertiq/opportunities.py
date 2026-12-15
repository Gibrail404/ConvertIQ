"""Group findings into ranked opportunities with a deterministic priority formula. No model is involved in ranking.

priority = 100 x severity_weight x breadth x confidence / effort
  severity_weight  3 high, 2 medium, 1 low (the worst rule in the group)
  breadth          share of items affected (1 for a site-wide issue), never below 0.02
  confidence       how directly the data proves the problem (0.5 to 0.95, per opportunity type)
  effort           1 low, 2 medium, 3 high
Impact is always labelled: observed (a count we read), estimated (with listed assumptions) or measured (an experiment verdict).
"""
from __future__ import annotations

from typing import Any

from . import rules as R

SEV = R.SEVERITY_WEIGHT

# key, title, area, rules, effort, confidence, action
TEMPLATES: list[dict[str, Any]] = [
    dict(key="prices", title="Fix products with no price", area="catalog", rules=["cat.no_price", "cat.price_outlier"], effort=1, confidence=0.95, action="Open each product in the store admin and set the correct price. Outliers are often a misplaced decimal."),
    dict(key="descriptions", title="Write complete product descriptions", area="catalog", rules=["cat.no_description", "cat.thin_description"], effort=2, confidence=0.9, action="Write descriptions of at least 30 words covering materials, fit or use, and care. Start with the products that have none."),
    dict(key="images", title="Add product images", area="catalog", rules=["cat.no_image", "cat.few_images"], effort=2, confidence=0.9, action="Upload at least 3 images per product, starting with products that have none."),
    dict(key="titles", title="Clean up product titles", area="catalog", rules=["cat.short_title", "cat.long_title", "cat.duplicate_title"], effort=1, confidence=0.85, action="Make titles specific (type, material, key attribute) and unique, between 15 and 150 characters."),
    dict(key="brand_type", title="Fill in brand and product type", area="catalog", rules=["cat.missing_vendor", "cat.missing_type", "cat.variant_overload"], effort=1, confidence=0.8, action="Set the brand and product type on every product so filters and structured data work."),
    dict(key="stock", title="Review a mostly sold-out catalog", area="catalog", rules=["cat.mostly_sold_out"], effort=3, confidence=0.7, action="Hide or archive products that will not return, and restock or replace the best sellers."),
    dict(key="page_errors", title="Repair broken pages and links", area="seo", rules=["seo.http_error", "seo.broken_internal_link"], effort=2, confidence=0.95, action="Restore or redirect each failing page, and fix or remove links that lead to errors."),
    dict(key="titles_meta", title="Fix page titles and meta descriptions", area="seo", rules=["seo.missing_title", "seo.title_length", "seo.duplicate_title", "seo.missing_meta", "seo.meta_length", "seo.duplicate_meta"], effort=1, confidence=0.9, action="Give every page a unique title (20 to 70 characters) and meta description (50 to 170 characters)."),
    dict(key="headings", title="Fix page headings", area="seo", rules=["seo.missing_h1", "seo.multiple_h1"], effort=1, confidence=0.9, action="Use exactly one H1 per page that names what the page is about."),
    dict(key="canonicals", title="Fix canonical links", area="seo", rules=["seo.missing_canonical", "seo.canonical_mismatch"], effort=1, confidence=0.85, action="Add a canonical link pointing to the page's own preferred URL."),
    dict(key="indexing", title="Make sure shoppers can find you in search", area="seo", rules=["seo.noindex_commercial", "seo.robots_blocks_catalog", "seo.no_sitemap"], effort=1, confidence=0.9, action="Remove noindex from product and collection pages, allow the catalog in robots.txt and publish a sitemap."),
    dict(key="structured_data", title="Add or correct product structured data", area="seo", rules=["seo.no_structured_data", "seo.structured_price_mismatch"], effort=2, confidence=0.85, action="Add schema.org Product markup with the real price and availability; make sure the price matches the visible one.",
         impact=dict(kind="estimated", noun="product pages become eligible for rich results in search", assumptions=["Eligibility is not a ranking or traffic guarantee.", "Assumes the markup passes Google's Rich Results validator.", "Counts only pages ConvertIQ sampled."])),
    dict(key="conv_trust", title="Show reviews, shipping and returns on product pages", area="conversion", rules=["conv.reviews", "conv.shipping", "conv.returns", "conv.trust"], effort=2, confidence=0.7, action="Add review stars, a delivery line, a returns promise and trust cues near the add to cart button. Test it as an A/B experiment."),
    dict(key="conv_content", title="Improve product page content", area="conversion", rules=["conv.images", "conv.description", "conv.price_clear", "conv.stock_clarity", "conv.structured_data"], effort=2, confidence=0.7, action="Strengthen images, description, price clarity and stock status on product pages."),
    dict(key="conv_cta", title="Make the add to cart button easy to find", area="conversion", rules=["conv.cta"], effort=1, confidence=0.65, action="Make the main purchase button more prominent. Test it as an A/B experiment."),
    dict(key="conv_site", title="Fix site-level basics", area="conversion", rules=["conv.https", "conv.viewport", "conv.meta", "conv.speed", "conv.weight"], effort=2, confidence=0.8, action="Fix the failed basics: HTTPS, mobile viewport, title and description, speed, page weight."),
    dict(key="conv_policy", title="Publish shipping and returns pages", area="conversion", rules=["conv.no_policy_pages"], effort=1, confidence=0.7, action="Publish clear shipping and returns policy pages and link them from the footer and product pages."),
    dict(key="collections", title="Fix empty, thin and sold-out collections", area="merch", rules=["merch.empty_collection", "merch.thin_collection", "merch.mostly_sold_out"], effort=2, confidence=0.8, action="Remove or fill empty and thin collections and replace sold-out products."),
    dict(key="collection_nav", title="Add filters and sorting to large collections", area="merch", rules=["merch.no_filters", "merch.no_sort"], effort=2, confidence=0.6, action="Turn on filters and sorting in your theme's collection settings."),
    dict(key="collection_mix", title="Rebalance collections", area="merch", rules=["merch.vendor_dominance", "merch.price_spread_wide", "merch.over_placed"], effort=2, confidence=0.6, action="Split very wide collections and reduce the same products appearing in many collections."),
]


def model_description() -> dict[str, Any]:
    return {"formula": "priority = 100 x severity weight x breadth x confidence / effort",
            "severity_weight": SEV, "breadth": "share of items affected, 1 for site-wide issues, at least 0.02", "confidence": "how directly the data proves the problem, set per opportunity type (0.5 to 0.95)",
            "effort": {"1": "low", "2": "medium", "3": "high"},
            "impact": {"observed": "a count read from the store", "estimated": "an estimate with its assumptions listed", "measured": "the verdict of an A/B experiment"},
            "ranking": "Fixed by this formula. The AI model can explain an opportunity and draft the work, never rank it."}


def build(counts: dict[str, int], totals: dict[str, int], dup_clusters: int, products_in_dups: int) -> list[dict[str, Any]]:
    """counts: rule id -> items affected (from findings). totals: items per entity type. Returns opportunities, unsorted."""
    out = []
    for t in TEMPLATES:
        per = {r: counts[r] for r in t["rules"] if counts.get(r)}
        if not per:
            continue
        sev = max(SEV[R.RULES[r]["severity"]] for r in per)
        entities = {R.RULES[r]["entity"] for r in per}
        if t["area"] == "conversion" and "page" in entities:
            denom_for = lambda r: totals.get("conv_page", 0) or 1
        else:
            denom_for = lambda r: 1 if R.RULES[r]["entity"] == "site" else (totals.get(R.RULES[r]["entity"], 0) or 1)
        # the group's breadth: the largest share any one rule reaches, so one wide problem is not diluted by narrow ones
        shares = {r: min(1.0, per[r] / denom_for(r)) for r in per}
        breadth = max(max(shares.values()), 0.02)
        main = max(per, key=lambda r: shares[r])
        affected, of = per[main], denom_for(main)
        noun = {"product": "products", "page": "pages", "site": "site-wide", "collection": "collections"}[R.RULES[main]["entity"]]
        imp = t.get("impact")
        if imp:
            kind, label, assumptions = imp["kind"], f"Up to {affected} {imp['noun']}", imp["assumptions"]
        else:
            kind, assumptions = "observed", []
            label = "Affects the whole site" if noun == "site-wide" else f"{affected} of {of} {noun} ({round(100 * affected / of)}%)"
        out.append({"key": t["key"], "title": t["title"], "area": t["area"], "rule_ids": list(per), "affected": affected, "of_total": of, "severity": {3: "high", 2: "medium", 1: "low"}[sev],
                    "impact_kind": kind, "impact_label": label, "assumptions": assumptions, "confidence": t["confidence"], "effort": t["effort"],
                    "priority": round(100 * sev * breadth * t["confidence"] / t["effort"], 2), "action": t["action"], "rule_counts": per})
    if dup_clusters:
        n = products_in_dups
        out.append({"key": "duplicates", "title": "Review duplicate products", "area": "merch", "rule_ids": [], "affected": n, "of_total": totals.get("product", 0) or 1, "severity": "medium",
                    "impact_kind": "observed", "impact_label": f"{dup_clusters} groups of near-identical products ({n} products)", "assumptions": [], "confidence": 0.75, "effort": 2,
                    "priority": round(100 * 2 * max(n / (totals.get("product", 1) or 1), 0.02) * 0.75 / 2, 2), "action": "Review each group: merge true duplicates into one product with variants, and keep distinct products distinct.", "rule_counts": {}})
    return sorted(out, key=lambda o: -o["priority"])

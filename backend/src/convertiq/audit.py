"""Store audit: deterministic checks on a store's public pages.

Every number in the result is counted here, in code. A check passes or fails per sampled product page; the check's
pass rate is the share of pages that pass. The overall score is the weighted mean of pass rates, scaled to 100.
No traffic data is involved, and the result says so.
"""
from __future__ import annotations

import re
import time
from collections import Counter
from typing import Any
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from . import catalog as cat
from .platform import LABEL, Detection, detect
from .safefetch import FetchError, Page, fetch, normalise_store_url

REVIEW_WIDGETS = ("judge.me", "judgeme", "yotpo", "loox", "stamped.io", "okendo", "trustpilot", "reviews.io", "bazaarvoice", "feefo", "ali-reviews", "shopify-product-reviews", "woocommerce-reviews", "comment-form-rating")
SHIP_RE = re.compile(r"free (shipping|delivery)|ships? (in|within)|delivery (in|within|time)|estimated delivery|dispatch(ed)? (in|within)|shipping (policy|info|cost)", re.I)
RETURN_RE = re.compile(r"\b(returns?|refunds?|money[- ]back|exchanges?)\b", re.I)
TRUST_RE = re.compile(r"secure (checkout|payment)|ssl|guarantee|warranty|trusted|verified|authentic|safe checkout", re.I)
SIZE_RE = re.compile(r"size (guide|chart)|sizing", re.I)
CTA_RE = re.compile(r"add to (cart|bag|basket)|buy now|add-to-cart|add_to_cart|single_add_to_cart_button", re.I)
URGENCY_RE = re.compile(r"only \d+ left|low stock|selling fast|limited (stock|time)", re.I)


# id, title, weight, severity when failing, what to test (recommendation template)
CHECKS: dict[str, dict[str, Any]] = {
    "reviews": dict(title="Customer reviews or rating shown", weight=3, why="Shoppers trust other shoppers. Pages with no visible reviews lose that proof.", test="Add a review summary (stars and count) near the price and measure add-to-cart rate."),
    "shipping": dict(title="Shipping information on the product page", weight=3, why="Unexpected delivery cost or time is a common reason to abandon.", test="Add a short delivery and shipping line under the add-to-cart button and measure add-to-cart rate."),
    "returns": dict(title="Returns or refund policy mentioned", weight=2, why="A clear returns promise lowers the risk of buying.", test="Add a visible returns line (for example 'free returns within N days') and measure add-to-cart rate."),
    "images": dict(title="At least 3 product images", weight=2, why="Shoppers cannot touch the product, so images carry the decision.", test="Add more angles or lifestyle images and measure product-page engagement and add-to-cart rate."),
    "description": dict(title="Product description of at least 60 words", weight=2, why="Thin descriptions leave questions unanswered.", test="Expand descriptions with materials, fit, use and care, then measure add-to-cart rate."),
    "structured_data": dict(title="Product structured data (schema.org)", weight=2, why="Helps search engines show price, stock and rating in results.", test="Add Product markup with price, availability and rating. This is an SEO fix, measured in search impressions, not an A/B test."),
    "cta": dict(title="Clear add-to-cart button found", weight=3, why="If the main button is hard to find, nobody can buy.", test="Make the add-to-cart button more prominent and measure add-to-cart rate."),
    "trust": dict(title="Trust signals (secure checkout, guarantee)", weight=1, why="Trust cues reduce hesitation at the moment of payment.", test="Add a secure-checkout and guarantee strip below the button and measure add-to-cart rate."),
    "stock_clarity": dict(title="Stock status is clear", weight=1, why="Shoppers want to know if the item is available.", test="Show clear in-stock or low-stock status near the price."),
    "price_clear": dict(title="Price is visible in page data", weight=2, why="A price that is hard to read or missing in data hurts trust and search listings.", test="Make the price larger and show any per-unit or total cost clearly."),
}
SITE_CHECKS = {
    "https": dict(title="Site uses HTTPS", weight=3),
    "viewport": dict(title="Mobile viewport is set", weight=3),
    "meta": dict(title="Page title and meta description present", weight=1),
    "speed": dict(title="Home page answered in under 1.5 seconds", weight=2),
    "weight": dict(title="Home page HTML under 1 MB", weight=1),
}


def page_signals(page: Page, catalog_words: int | None = None) -> dict[str, Any]:
    soup = BeautifulSoup(page.text, "lxml")
    text = soup.get_text(" ", strip=True)
    low = page.text.lower()
    ld = cat.jsonld_product(page.text)
    offers = (ld or {}).get("offers")
    if isinstance(offers, list):
        offers = offers[0] if offers else None
    imgs = {i.get("src") or i.get("data-src") for i in soup.find_all("img") if (i.get("src") or i.get("data-src"))}
    ld_imgs = (ld or {}).get("image")
    n_imgs = max(len(imgs), len(ld_imgs) if isinstance(ld_imgs, list) else (1 if ld_imgs else 0))
    desc_words = len(re.findall(r"\w+", (ld or {}).get("description", "") or "")) or len(re.findall(r"\w+", " ".join(el.get_text(" ") for el in soup.select("[class*=description], [id*=description], .product__description, .woocommerce-product-details__short-description"))))
    return {
        "url": page.url,
        "title": ((soup.find("meta", property="og:title") or {}).get("content") or (soup.title.string if soup.title else "") or "").strip()[:120],
        "image": (soup.find("meta", property="og:image") or {}).get("content") or (ld_imgs[0] if isinstance(ld_imgs, list) and ld_imgs else ld_imgs if isinstance(ld_imgs, str) else None),
        "reviews": bool((ld or {}).get("aggregateRating")) or any(w in low for w in REVIEW_WIDGETS),
        "shipping": bool(SHIP_RE.search(text)),
        "returns": bool(RETURN_RE.search(text)),
        "images": n_imgs >= 3,
        "image_count": n_imgs,
        "description": max(desc_words, catalog_words or 0) >= 60,
        "description_words": max(desc_words, catalog_words or 0),
        "structured_data": bool(ld),
        "cta": bool(CTA_RE.search(low)),
        "trust": bool(TRUST_RE.search(text)),
        "stock_clarity": bool((offers or {}).get("availability")) or bool(re.search(r"in stock|out of stock|sold out|only \d+ left", text, re.I)),
        "price_clear": bool((offers or {}).get("price") or (offers or {}).get("lowPrice")) or bool(re.search(r"[$€£₹]\s?\d|\d\s?(USD|EUR|GBP|INR)", text)),
        "urgency_seen": bool(URGENCY_RE.search(text)),
        "size_guide_seen": bool(SIZE_RE.search(text)),
        "ms": page.ms,
    }


def find_logo(soup: BeautifulSoup, origin: str) -> str | None:
    from urllib.parse import urljoin
    import json as _json
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            data = _json.loads(s.string or "")
        except ValueError:
            continue
        for d in (data if isinstance(data, list) else [data]):
            if isinstance(d, dict) and d.get("@type") in ("Organization", "OnlineStore", "Store"):
                lg = d.get("logo")
                lg = lg.get("url") if isinstance(lg, dict) else lg
                if isinstance(lg, str) and lg:
                    return urljoin(origin, lg)
    for sel in ({"rel": "apple-touch-icon"}, {"rel": "icon"}, {"rel": "shortcut icon"}):
        el = soup.find("link", attrs=sel)
        if el and el.get("href"):
            return urljoin(origin, el["href"])
    og = soup.find("meta", property="og:image")
    return urljoin(origin, og["content"]) if og and og.get("content") else None


def run_audit(raw_url: str, max_pages: int = 8, progress: Any = None, budget: float = 75.0) -> dict[str, Any]:
    emit = progress or (lambda *a, **k: None)      # emit(kind, text, **extra): lets a caller show each step as it happens
    origin = normalise_store_url(raw_url)
    base = urlparse(origin)
    origin = f"{base.scheme}://{base.netloc}"
    notes: list[str] = []
    deadline = time.monotonic() + budget       # one wall-clock budget for the whole audit: a slow site yields a partial result, not a hang
    try:
        home = fetch(origin)
    except FetchError as e:
        raise FetchError(f"Could not open the store: {e}") from None
    blocked = home.status >= 400
    if blocked:
        # Many stores refuse automated visitors on the home page but leave their catalog and sitemap open, so try those before giving up.
        emit("open", f"The home page answered HTTP {home.status} (the store blocks automated visitors). Trying the public catalog and sitemap instead.", ok=False)
        home = Page(home.url, home.status, "", {}, home.ms)          # never parse or detect from a block page
    else:
        emit("open", f"Opened {base.netloc} in {home.ms} ms", ok=True)
    det = detect(home.text, home.headers)
    soup = BeautifulSoup(home.text, "lxml")
    title = (soup.title.string or "").strip() if soup.title else ""
    og = soup.find("meta", property="og:site_name")
    name = (og["content"].strip() if og and og.get("content") else "") or title.split("|")[0].split("-")[0].strip() or base.netloc.removeprefix("www.")

    if len(name) < 2 or "://" in name or name.lower().startswith("just another"):
        name = base.netloc.removeprefix("www.")
    products: list[cat.Product] = []
    readers = {"shopify": cat.shopify_products, "woocommerce": cat.woo_products, "wordpress": cat.woo_products, "magento": cat.magento_products}
    first = readers.get(det.platform)
    for fn in ([first] if first else []) + [f for f in (cat.shopify_products, cat.woo_products, cat.magento_products) if f is not first]:
        try:
            products = fn(origin)
        except FetchError:
            products = []
        if products:
            break
    if products:                       # the catalog API tells us the platform for sure, even when the page markup did not
        src = {"shopify products.json": "shopify", "woocommerce store api": "woocommerce", "magento graphql": "magento"}.get(products[0].source)
        if src and det.platform != src:
            det = Detection(src, LABEL.get(src, src), det.signals + [products[0].source])
    catalog_source = products[0].source if products else None
    emit("detect", f"Platform: {det.label}" + (f" (read {len(products)} products from {catalog_source})" if products else " (no public product list, using page links)"), ok=True)
    if det.platform in ("shopify", "woocommerce", "magento") and not products:
        notes.append("The public product list was not available (the store may have turned it off), so product pages were found from the sitemap and home page instead.")

    if det.platform == "magento" and "RootCmp_" in det.signals:
        notes.append("This store is a headless Magento storefront that draws many page parts in the browser. The catalog numbers come from its public product data, but checks that read page content (reviews, shipping, returns) may under-report.")
    urls = [p.url for p in products if p.url][:max_pages] if products else []
    if len(urls) < max_pages:
        for u in cat.product_links(origin, home, max_pages):
            if u not in urls:
                urls.append(u)
            if len(urls) >= max_pages:
                break
    if blocked and not urls:
        raise FetchError(f"{base.netloc.removeprefix('www.')} blocks automated visitors (HTTP {home.status}) and its public catalog and sitemap could not be read either, so there is nothing to audit. "
                         "This is the store's own bot protection, not a fault in the link. Stores on Shopify or WooCommerce usually still work; large retail sites with strict protection do not.")
    if blocked:
        notes.append(f"The home page answered HTTP {home.status} because the store blocks automated visitors, so it was skipped. Products and product pages were read from the public catalog and sitemap. Home page checks (mobile viewport, title and description, speed, page weight) were not run.")
    words_by_url = {p.url: p.description_words for p in products}
    pages: list[dict[str, Any]] = []
    for u in urls[:max_pages]:
        if time.monotonic() > deadline:
            notes.append(f"The audit stopped reading after {int(budget)} seconds because the site was slow, so it covers {len(pages)} of {min(len(urls), max_pages)} planned product pages.")
            break
        try:
            pg = fetch(u)
            if pg.status == 200:
                pages.append(page_signals(pg, words_by_url.get(u)))
                emit("page", f"Checked product page {urlparse(u).path[:60]}", ok=True, url=u)
        except FetchError:
            emit("page", f"Could not read {urlparse(u).path[:60]}", ok=False, url=u)
            continue
    if not pages:
        notes.append("No product pages could be read, so product checks were skipped. The site may block automated visitors or render products only with JavaScript.")

    site = {
        "https": home.url.startswith("https://"),
        "viewport": bool(soup.find("meta", attrs={"name": "viewport"})),
        "meta": bool(title) and bool(soup.find("meta", attrs={"name": "description"})),
        "speed": home.ms < 1500,
        "weight": len(home.text.encode()) < 1_000_000,
    }
    checks: list[dict[str, Any]] = []
    for cid, c in CHECKS.items():
        if not pages:
            break
        ok = [p for p in pages if p[cid]]
        bad = [p for p in pages if not p[cid]]
        rate = len(ok) / len(pages)
        checks.append({"id": cid, "scope": "product", "title": c["title"], "weight": c["weight"], "passed": len(ok), "total": len(pages), "pass_rate": round(rate, 3),
                       "status": "pass" if rate >= 0.8 else "warn" if rate >= 0.5 else "fail", "why": c["why"], "failing_urls": [p["url"] for p in bad][:4]})
    for cid, c in SITE_CHECKS.items():
        if blocked and cid != "https":
            continue          # the home page was not readable, so a result here would be a guess
        checks.append({"id": cid, "scope": "site", "title": c["title"], "weight": c["weight"], "passed": int(site[cid]), "total": 1, "pass_rate": float(site[cid]), "status": "pass" if site[cid] else "fail", "why": "", "failing_urls": []})
    wsum = sum(c["weight"] for c in checks)
    # With no readable product page the score would only describe the home page, so it is withheld instead of shown as a misleading number.
    score = round(100 * sum(c["weight"] * c["pass_rate"] for c in checks) / wsum, 1) if wsum and pages else None

    recs = []
    for c in sorted((c for c in checks if c["scope"] == "product" and c["status"] != "pass"), key=lambda c: (-c["weight"], c["pass_rate"])):
        sev = "high" if c["status"] == "fail" and c["weight"] >= 2 else "medium"
        recs.append({"check_id": c["id"], "title": CHECKS[c["id"]]["test"].split(" and measure")[0].split(", then measure")[0], "rationale": f"{c['title']}: only {c['passed']} of {c['total']} sampled product pages pass. {c['why']}", "test": CHECKS[c["id"]]["test"], "severity": sev, "evidence": {"passed": c["passed"], "total": c["total"], "examples": c["failing_urls"],
                     "pages": [{"url": p["url"], "title": p["title"], "image": p["image"]} for p in pages if not p[c["id"]]][:4]}})

    prices = [p.price for p in products if p.price]
    emit("score", (f"Counted {len(checks)} checks over {len(pages)} pages. Score {score}" if score is not None else "No product page could be read, so no score"), ok=score is not None)
    return {
        "url": origin, "name": name, "platform": det.platform, "platform_label": det.label, "platform_signals": det.signals,
        "catalog": {"source": catalog_source, "products_read": len(products), "median_price": sorted(prices)[len(prices) // 2] if prices else None,
                    "out_of_stock": sum(1 for p in products if p.in_stock is False), "with_reviews": sum(1 for p in products if p.reviews)},
        "logo": find_logo(soup, origin),
        "products_preview": [{"title": p.title, "url": p.url, "image": p.image, "price": p.price, "currency": p.currency, "in_stock": p.in_stock} for p in products[:24]],
        "page_cards": [{"url": p["url"], "title": p["title"], "image": p["image"], "missing": [cid for cid in CHECKS if not p[cid]]} for p in pages],
        "pages_sampled": len(pages), "checks": checks, "score": score, "recommendations": recs, "notes": notes,
        "coverage": "full" if pages else "site_only", "home": {"status": home.status, "ms": home.ms, "bytes": len(home.text.encode()), "title": title},
        "limits": "This audit reads public pages only. It has no traffic or sales data, so it cannot say how much any issue costs. Install the tracking snippet to measure that.",
        "page_signal_counts": dict(Counter(k for p in pages for k, v in p.items() if v is True)),
    }

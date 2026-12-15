"""A store with every catalog and SEO defect planted on known products and pages, so the rules can be scored exactly."""
from __future__ import annotations

import json
from typing import Any

N = 20
GOOD_DESC = "Soft premium cotton tee made for everyday wear with a relaxed fit and durable stitching " * 3      # well over 30 words


def product_json(i: int) -> dict[str, Any]:
    p: dict[str, Any] = {"title": f"Classic Cotton Tee {i}", "handle": f"item-{i}", "body_html": f"<p>{GOOD_DESC}</p>", "images": [1, 2, 3], "vendor": "Acme", "product_type": "Tee", "tags": "cotton",
                         "options": [], "variants": [{"price": f"{20 + i}.00", "available": True}]}
    if i == 0: p["body_html"] = ""
    if i == 1: p["body_html"] = "<p>Soft tee for daily wear.</p>"
    if i == 2: p["images"] = []
    if i == 3: p["images"] = [1]
    if i == 4: p["variants"] = [{"price": "0.00", "available": True}]
    if i == 5: p["variants"] = [{"price": "99999.00", "available": True}]
    if i == 6: p["title"] = "Hat"
    if i == 7: p["title"] = "Classic Cotton Tee Duplicate"
    if i == 8: p["title"] = "Classic Cotton Tee Duplicate"
    if i == 10: p["vendor"] = ""
    if i == 11: p["product_type"] = ""
    return p


def page_html(i: int, origin: str) -> tuple[int, str]:
    """HTML of product page i, with the planted page-level defect (if any)."""
    price = {4: 0.0, 5: 99999.0}.get(i, float(20 + i))
    title = f"Classic Cotton Tee {i} premium cotton | Acme"
    meta = f"Premium cotton tee number {i} in stock now with free delivery and easy returns on every order."
    h1 = "<h1>Classic tee</h1>"
    canonical = f'<link rel="canonical" href="{origin}/products/item-{i}">'
    robots = ""
    ld_price = price
    ld = True
    if i == 0: title = ""
    if i == 1: meta = ""
    if i == 2: h1 = ""
    if i == 3: h1 = "<h1>Classic tee</h1><h1>Again</h1>"
    if i == 4: canonical = ""
    if i == 5: canonical = f'<link rel="canonical" href="{origin}/products/other-thing">'
    if i == 6: robots = '<meta name="robots" content="noindex,follow">'
    if i == 7: ld = False
    if i == 8: ld_price = price + 5
    if i == 9: return 404, "not found"
    if i in (10, 11): title = "Premium cotton tee shared page title | Acme"
    if i == 12: title = "Classic Cotton Tee twelve premium cotton long sleeve limited edition summer collection | Acme store"
    ldjson = f'<script type="application/ld+json">{json.dumps({"@type": "Product", "name": "Tee", "offers": {"price": ld_price, "priceCurrency": "USD"}})}</script>' if ld else ""
    return 200, f'<html><head>{"<title>" + title + "</title>" if title else ""}{"<meta name=description content=" + chr(34) + meta + chr(34) + ">" if meta else ""}{canonical}{robots}{ldjson}</head><body>{h1}<p>Tee {i}</p><a href="/">Home</a></body></html>'


def clean_page(name: str, origin: str, path: str, extra: str = "") -> str:
    return (f'<html><head><title>{name} of the Plant Shop | Everything for everyday</title><meta name="description" content="{name} at the Plant Shop: browse the range, free delivery and easy returns on all orders today.">'
            f'<link rel="canonical" href="{origin}{path}"></head><body><h1>{name}</h1>{extra}</body></html>')


def handler(path: str, q: dict, origin: str):
    js = "application/json"
    if path == "/robots.txt":
        return 200, "text/plain", f"User-agent: *\nDisallow: /cart\nSitemap: {origin}/sitemap.xml\n", {}
    if path == "/products.json":
        page = int((q.get("page") or [1])[0])
        return 200, js, json.dumps({"products": [product_json(i) for i in range(N)] if page == 1 else []}), {}
    if path == "/collections.json":
        return 200, js, json.dumps({"collections": [{"handle": "all-tees", "title": "All tees", "products_count": N}]}), {}
    if path == "/collections/all-tees/products.json":
        page = int((q.get("page") or [1])[0])
        return 200, js, json.dumps({"products": [{"handle": f"item-{i}"} for i in range(N)] if page == 1 else []}), {}
    if path == "/sitemap.xml":
        urls = [f"{origin}/products/item-{i}" for i in range(N)] + [f"{origin}/collections/all-tees", f"{origin}/policies/shipping-policy"]
        return 200, "application/xml", "<urlset>" + "".join(f"<url><loc>{u}</loc></url>" for u in urls) + "</urlset>", {}
    if path == "/":
        return 200, "text/html", clean_page("Home", origin, "/", '<a href="/missing-page">Old sale</a><a href="/collections/all-tees">Tees</a>'), {}
    if path == "/collections/all-tees":
        return 200, "text/html", clean_page("All tees", origin, path), {}
    if path == "/policies/shipping-policy":
        return 200, "text/html", clean_page("Shipping policy", origin, path), {}
    if path.startswith("/products/item-"):
        i = int(path.rsplit("-", 1)[1])
        if 0 <= i < N:
            code, body = page_html(i, origin)
            return code, "text/html", body, {}
    return 404, "text/plain", "not found", {}


def expected(origin: str) -> dict[str, set[str]]:
    u = lambda i: f"{origin}/products/item-{i}"
    return {
        "cat.no_description": {u(0)}, "cat.thin_description": {u(1)}, "cat.no_image": {u(2)}, "cat.few_images": {u(3)}, "cat.no_price": {u(4)}, "cat.price_outlier": {u(5)},
        "cat.short_title": {u(6)}, "cat.duplicate_title": {u(7), u(8)}, "cat.missing_vendor": {u(10)}, "cat.missing_type": {u(11)},
        "seo.http_error": {u(9)}, "seo.missing_title": {u(0)}, "seo.title_length": {u(12)}, "seo.duplicate_title": {u(10), u(11)}, "seo.missing_meta": {u(1)}, "seo.missing_h1": {u(2)},
        "seo.multiple_h1": {u(3)}, "seo.missing_canonical": {u(4)}, "seo.canonical_mismatch": {u(5)}, "seo.noindex_commercial": {u(6)}, "seo.no_structured_data": {u(7)},
        "seo.structured_price_mismatch": {u(8)}, "seo.broken_internal_link": {origin + "/"},
    }

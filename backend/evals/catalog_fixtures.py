"""Synthetic stores that behave like Shopify and WooCommerce public catalogs, with known contents, so a crawl can be scored exactly."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

Reply = tuple[int, str, str, dict[str, str]]


def _paged(items: list, q: dict, default: int) -> list:
    limit = int((q.get("limit") or q.get("per_page") or [default])[0])
    page = int((q.get("page") or [1])[0])
    return items[(page - 1) * limit: page * limit]


class Truth:
    """What was planted: product handles, prices, stock, and which collection holds which product."""

    def __init__(self, n: int = 600, n_collections: int = 6):
        self.n = n
        self.products = [{"handle": f"item-{i}", "title": f"Item {i}", "price": f"{10 + (i % 37)}.50", "available": i % 5 != 0} for i in range(n)]
        self.collections = {f"col-{k}": [p["handle"] for i, p in enumerate(self.products) if i % n_collections == k] for k in range(n_collections)}
        self.collections["sale"] = [p["handle"] for i, p in enumerate(self.products) if i % 10 == 0]


def shopify_like(truth: Truth, robots: str = "User-agent: *\nDisallow: /cart\nSitemap: {origin}/sitemap.xml\n", hits: list[str] | None = None) -> Callable[[str, dict, str], Reply]:
    def handle(path: str, q: dict, origin: str) -> Reply:
        if hits is not None:
            hits.append(path)
        js = "application/json"
        if path == "/robots.txt":
            return (500 if robots == "ERR500" else 404 if robots == "NONE" else 200), "text/plain", robots.replace("{origin}", origin), {}
        if path == "/products.json":
            items = _paged([{"title": p["title"], "handle": p["handle"], "body_html": "<p>" + "word " * 40 + "</p>", "images": [1, 2, 3], "vendor": "Acme", "product_type": "Tee", "tags": "cotton, summer",
                             "options": [{"name": "Size", "values": ["S", "M"]}], "variants": [{"price": p["price"], "available": p["available"]}]} for p in truth.products], q, 30)
            return 200, js, json.dumps({"products": items}), {}
        if path == "/collections.json":
            items = [{"handle": h, "title": h.title(), "products_count": len(m)} for h, m in truth.collections.items()]
            return 200, js, json.dumps({"collections": _paged(items, q, 30)}), {}
        parts = path.strip("/").split("/")
        if len(parts) == 3 and parts[0] == "collections" and parts[2] == "products.json" and parts[1] in truth.collections:
            members = [{"handle": h, "title": h} for h in truth.collections[parts[1]]]
            return 200, js, json.dumps({"products": _paged(members, q, 30)}), {}
        if path == "/sitemap.xml":
            return 200, "application/xml", f"<sitemapindex><sitemap><loc>{origin}/sitemap_products_1.xml</loc></sitemap><sitemap><loc>{origin}/sitemap_collections_1.xml</loc></sitemap></sitemapindex>", {}
        if path == "/sitemap_products_1.xml":
            return 200, "application/xml", "<urlset>" + "".join(f"<url><loc>{origin}/products/{p['handle']}</loc></url>" for p in truth.products) + "</urlset>", {}
        if path == "/sitemap_collections_1.xml":
            return 200, "application/xml", "<urlset>" + "".join(f"<url><loc>{origin}/collections/{h}</loc></url>" for h in truth.collections) + f"<url><loc>{origin}/policies/shipping-policy</loc></url></urlset>", {}
        return 404, "text/plain", "not found", {}
    return handle


def woo_like(truth: Truth) -> Callable[[str, dict, str], Reply]:
    cats = list(truth.collections)

    def handle(path: str, q: dict, origin: str) -> Reply:
        js = "application/json"
        if path == "/robots.txt":
            return 404, "text/plain", "", {}
        if path == "/wp-json/wc/store/v1/products":
            items = [{"name": p["title"], "slug": p["handle"], "permalink": f"{origin}/product/{p['handle']}/", "is_in_stock": p["available"],
                      "prices": {"price": str(int(float(p["price"]) * 100)), "currency_code": "USD", "currency_minor_unit": 2},
                      "images": [1, 2], "description": "word " * 40, "short_description": "", "variations": [],
                      "attributes": [{"name": "Size", "terms": [{"name": "M"}]}],
                      "categories": [{"slug": c, "name": c.title()} for c in cats if p["handle"] in truth.collections[c]]} for p in truth.products]
            return 200, js, json.dumps(_paged(items, q, 100)), {"X-WP-Total": str(len(items))}
        if path == "/wp-json/wc/store/v1/products/categories":
            return 200, js, json.dumps([{"slug": c, "name": c.title(), "count": len(truth.collections[c]), "permalink": f"{origin}/product-category/{c}/"} for c in cats]), {}
        if path == "/sitemap.xml":
            return 200, "application/xml", "<urlset>" + "".join(f"<url><loc>{origin}/product/{p['handle']}/</loc></url>" for p in truth.products[:50]) + "</urlset>", {}
        return 404, "text/plain", "not found", {}
    return handle


def serve_dynamic(handler: Callable[[str, dict, str], Reply]):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            u = urlparse(self.path)
            origin = f"http://127.0.0.1:{self.server.server_port}"
            code, ctype, body, headers = handler(u.path, parse_qs(u.query), origin)
            self.send_response(code); self.send_header("Content-Type", ctype)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers(); self.wfile.write(body.encode())

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_port}", srv.shutdown

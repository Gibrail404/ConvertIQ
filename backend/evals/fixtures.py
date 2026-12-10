"""Synthetic stores with PLANTED defects, so every expected finding is known by construction (no human labelling guesswork).

Each store is three product pages whose features are switched on or off independently of the audit code. The audit is then
scored against what was planted. Trigger words are chosen so that one feature never leaks into another check.
"""
from __future__ import annotations

import json
import random
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

CHECKS = ["reviews", "shipping", "returns", "images", "description", "structured_data", "cta", "trust", "stock_clarity", "price_clear"]
FILLER = "soft cotton tee comfortable relaxed fit made for everyday wear " * 8        # about 70 words, no trigger words


def expected_status(passing: int, total: int) -> str:
    """The documented rule (README): pass at 80 percent of pages or more, warn at 50 percent, else fail. Written here on its own, not imported."""
    r = passing / total
    return "pass" if r >= 0.8 else "warn" if r >= 0.5 else "fail"


def product_html(i: int, f: dict[str, bool]) -> str:
    head = ""
    if f["structured_data"]:
        head += '<script type="application/ld+json">{"@type":"Product","name":"Item %d"}</script>' % i
    if f["reviews"]:
        head += '<script src="https://cdn.judge.me/widget.js"></script>'
    body = [f"<h1 class='product-title'>Item {i}</h1>"]
    body.append("".join(f"<img src='/img/{i}-{n}.jpg'>" for n in range(4 if f["images"] else 1)))
    body.append(f"<div class='product__description'><p>{FILLER if f['description'] else 'Nice tee.'}</p></div>")
    body.append("<p class='price'>$24.00</p>" if f["price_clear"] else "<p class='price'>Contact us for the price</p>")
    body.append("<p>In stock</p>" if f["stock_clarity"] else "")
    body.append("<button class='add-btn' type='submit'>Add to cart</button>" if f["cta"] else "<button class='more' type='button'>Details</button>")
    body.append("<p>Free shipping on all orders</p>" if f["shipping"] else "")
    body.append("<p>Easy returns and refunds</p>" if f["returns"] else "")
    body.append("<p>Secure checkout and a satisfaction guarantee</p>" if f["trust"] else "")
    return f"<html><head><title>Item {i}</title>{head}</head><body>{''.join(body)}</body></html>"


def home_html(n_pages: int, viewport: bool, meta: bool) -> str:
    v = '<meta name="viewport" content="width=device-width">' if viewport else ""
    d = '<meta name="description" content="A shop">' if meta else ""
    links = "".join(f'<a href="/products/item-{i}">Item {i}</a>' for i in range(n_pages))
    return f"<html><head><title>Eval Shop</title>{v}{d}</head><body>{links}</body></html>"


def make_store(sid: str, pages: list[dict[str, bool]], viewport: bool = True, meta: bool = True, extra: dict[str, str] | None = None) -> dict:
    routes = {"/": home_html(len(pages), viewport, meta)}
    for i, f in enumerate(pages):
        routes[f"/products/item-{i}"] = product_html(i, f)
    routes.update(extra or {})
    truth = {c: expected_status(sum(p[c] for p in pages), len(pages)) for c in CHECKS}
    truth["viewport"] = "pass" if viewport else "fail"
    truth["meta"] = "pass" if meta else "fail"
    return {"id": sid, "routes": routes, "truth": truth, "pages": pages}


def generated_stores(n: int = 24, seed: int = 7) -> list[dict]:
    rng = random.Random(seed)
    stores = []
    for k in range(n):
        q = [0.15, 0.4, 0.65, 0.9][k % 4]          # store quality: how likely each page has each feature
        pages = [{c: rng.random() < q for c in CHECKS} for _ in range(3)]
        stores.append(make_store(f"gen-{k:02d}", pages, viewport=rng.random() < 0.8, meta=rng.random() < 0.7))
    return stores


def known_limit_stores() -> list[dict]:
    """Cases where a static read of the HTML cannot see what a shopper sees. They are reported apart and never counted in the headline."""
    full = {c: True for c in CHECKS}
    js_reviews = dict(full)                         # reviews drawn by an unrecognised widget: shopper sees stars, the HTML has none we know
    s1 = make_store("limit-unknown-review-widget", [js_reviews] * 3)
    for r in s1["routes"]:
        s1["routes"][r] = s1["routes"][r].replace("https://cdn.judge.me/widget.js", "https://cdn.example-reviews.test/w.js")
    s1["limit_checks"] = {"reviews": "pass"}        # truth: shoppers see reviews
    js_ship = dict(full)                            # shipping line injected by JavaScript after load
    s2 = make_store("limit-js-shipping", [js_ship] * 3)
    for r in s2["routes"]:
        s2["routes"][r] = s2["routes"][r].replace("<p>Free shipping on all orders</p>", "<script>document.body.append('Free shipping on all orders')</script>")
    s2["limit_checks"] = {"shipping": "pass"}
    return [s1, s2]


class _Handler(BaseHTTPRequestHandler):
    routes: dict[str, str] = {}

    def do_GET(self):
        body = self.routes.get(self.path.split("?")[0])
        if body is None:
            self.send_response(404); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(body.encode())

    def log_message(self, *a):
        pass


def serve(routes: dict[str, str]):
    """Start a throwaway local web server for one store. Returns (base_url, stop)."""
    handler = type("H", (_Handler,), {"routes": routes})
    srv = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_port}", srv.shutdown


def dump_labels(stores: list[dict]) -> str:
    return json.dumps({s["id"]: s["truth"] for s in stores}, indent=1)

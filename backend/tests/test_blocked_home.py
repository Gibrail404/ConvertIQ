"""A store that refuses automated visitors on the home page but leaves its catalog open must still be audited, and a fully blocked one must say why."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from convertiq.audit import run_audit
from convertiq.safefetch import FetchError

PRODUCT = ("<html><head><title>Mug</title></head><body><h1>Mug</h1><button>Add to cart</button>"
           "<img src='1.jpg'><img src='2.jpg'><img src='3.jpg'> $12.00 In stock</body></html>")
CATALOG = {"products": [{"title": "Mug", "handle": "mug", "body_html": "<p>nice</p>", "images": [1, 2, 3], "variants": [{"price": "12.00", "available": True}]}]}


def _serve(open_catalog: bool):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if open_catalog and self.path.startswith("/products.json"):
                body, code, ctype = json.dumps(CATALOG), 200, "application/json"
            elif open_catalog and self.path == "/products/mug":
                body, code, ctype = PRODUCT, 200, "text/html"
            else:
                body, code, ctype = "Access Denied", 403, "text/html"      # the home page, and everything else when fully blocked
            self.send_response(code); self.send_header("Content-Type", ctype); self.end_headers(); self.wfile.write(body.encode())

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_port}", srv.shutdown


def test_blocked_home_falls_back_to_the_catalog(store_url):
    url, stop = _serve(open_catalog=True)
    try:
        res = run_audit(url)
    finally:
        stop()
    assert res["pages_sampled"] == 1 and res["catalog"]["products_read"] == 1
    assert res["home"]["status"] == 403
    assert any("blocks automated visitors" in n for n in res["notes"])
    ids = {c["id"] for c in res["checks"]}
    assert "viewport" not in ids and "speed" not in ids and "reviews" in ids      # home-page checks are skipped, never guessed


def test_fully_blocked_store_gets_a_clear_reason(store_url):
    url, stop = _serve(open_catalog=False)
    try:
        with pytest.raises(FetchError) as e:
            run_audit(url)
    finally:
        stop()
    assert "blocks automated visitors (HTTP 403)" in str(e.value) and "not a fault in the link" in str(e.value)


def test_slow_site_returns_a_partial_result(store_url):
    res = run_audit(store_url, budget=0.0)            # budget already spent: reads no product page, says so, does not hang or crash
    assert res["pages_sampled"] == 0 and any("stopped reading" in n for n in res["notes"])

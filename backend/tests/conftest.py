import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["CONVERTIQ_ALLOW_PRIVATE_FETCH"] = "1"
os.environ["CONVERTIQ_WORKER"] = "inline"
os.environ["CONVERTIQ_CRAWL_DELAY"] = "0"
os.environ["CONVERTIQ_CORS_ORIGINS"] = "http://localhost:3000"

import pytest

GOOD = """<html><head><title>Good Shop</title><meta name="description" content="x"><meta name="viewport" content="width=device-width">
<script type="application/ld+json">{"@type":"Product","name":"Mug","description":"%s","image":["a","b","c"],"offers":{"price":"12.00","availability":"InStock"},"aggregateRating":{"ratingValue":"4.8"}}</script></head>
<body><div>Free shipping. Easy returns within 30 days. Secure checkout guarantee.</div><button>Add to cart</button><img src="1.jpg"><img src="2.jpg"><img src="3.jpg"> In stock $12.00</body></html>""" % ("word " * 80)
BARE = "<html><head><title>Bare</title></head><body><p>Mug</p></body></html>"
HOME = '<html><head><title>Test Shop</title><meta name="viewport" content="width=device-width"><meta name="description" content="d"><link href="https://cdn.shopify.com/s/x.css"></head><body><a href="/products/good">g</a><a href="/products/bare">b</a></body></html>'
PRODUCTS = {"products": [{"title": "Good", "handle": "good", "body_html": "<p>" + "word " * 80 + "</p>", "images": [1, 2, 3], "variants": [{"price": "12.00", "available": True}]},
                         {"title": "Bare", "handle": "bare", "body_html": "<p>short</p>", "images": [1], "variants": [{"price": "5.00", "available": False}]}]}


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        routes = {"/": HOME, "/products/good": GOOD, "/products/bare": BARE}
        if self.path.startswith("/products.json"):
            body, ctype = json.dumps(PRODUCTS), "application/json"
        elif self.path in routes:
            body, ctype = routes[self.path], "text/html"
        else:
            self.send_response(404); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Type", ctype); self.end_headers(); self.wfile.write(body.encode())

    def log_message(self, *a):
        pass


@pytest.fixture(scope="session")
def store_url():
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient
    from convertiq.api import create_app
    return TestClient(create_app())


@pytest.fixture()
def user(client):
    r = client.post("/v1/auth/signup", json={"email": "a@example.com", "password": "password123", "name": "Ana"})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}

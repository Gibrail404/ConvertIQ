"""Read a store's public product catalog without any login.

Shopify exposes /products.json, WooCommerce exposes /wp-json/wc/store/v1/products. For other platforms we fall back
to product links found in the sitemap or home page, and read schema.org Product data from each page.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .safefetch import FetchError, Page, fetch


@dataclass
class Product:
    title: str
    url: str
    price: float | None = None
    currency: str | None = None
    images: int = 0
    image: str | None = None
    description_words: int = 0
    in_stock: bool | None = None
    variants: int = 1
    rating: float | None = None
    reviews: int | None = None
    source: str = ""
    extra: dict = field(default_factory=dict)


def _words(html: str) -> int:
    return len(re.findall(r"\w+", BeautifulSoup(html or "", "lxml").get_text(" ")))


def _first_image(images) -> str | None:
    first = (images or [None])[0]
    if isinstance(first, dict):
        return first.get("src") or first.get("thumbnail")
    return first if isinstance(first, str) else None


def _json(url: str):
    try:
        p = fetch(url, accept="application/json")
        if p.status != 200:
            return None
        return json.loads(p.text)
    except (FetchError, ValueError):
        return None


def shopify_products(origin: str, limit: int = 250) -> list[Product]:
    data = _json(f"{origin}/products.json?limit={min(limit, 250)}")
    out: list[Product] = []
    for p in (data or {}).get("products", [])[:limit]:
        variants = p.get("variants") or []
        prices = [float(v["price"]) for v in variants if v.get("price") not in (None, "")]
        out.append(Product(title=p.get("title", ""), url=f"{origin}/products/{p.get('handle', '')}", price=min(prices) if prices else None,
                           images=len(p.get("images") or []), image=_first_image(p.get("images")), description_words=_words(p.get("body_html", "")),
                           in_stock=any(v.get("available") for v in variants) if variants else None, variants=len(variants) or 1, source="shopify products.json",
                           extra={"vendor": p.get("vendor"), "type": p.get("product_type"), "tags": p.get("tags")}))
    return out


def woo_products(origin: str, limit: int = 100) -> list[Product]:
    data = _json(f"{origin}/wp-json/wc/store/v1/products?per_page={min(limit, 100)}")
    out: list[Product] = []
    for p in data if isinstance(data, list) else []:
        pr = p.get("prices") or {}
        minor = int(pr.get("currency_minor_unit", 2) or 2)
        try:
            price = int(pr.get("price")) / (10 ** minor)
        except (TypeError, ValueError):
            price = None
        rating = p.get("average_rating")
        out.append(Product(title=p.get("name", ""), url=p.get("permalink", ""), price=price, currency=pr.get("currency_code"),
                           images=len(p.get("images") or []), image=_first_image(p.get("images")), description_words=_words((p.get("description") or "") + " " + (p.get("short_description") or "")),
                           in_stock=p.get("is_in_stock"), variants=max(1, len(p.get("variations") or [])),
                           rating=float(rating) if rating not in (None, "", "0") else None, reviews=p.get("review_count"), source="woocommerce store api"))
    return out


PRODUCT_HINT = re.compile(r"/(products?|p|item|shop|catalog|dp)/[^/?#]+", re.I)


def product_links(origin: str, home: Page, limit: int = 12) -> list[str]:
    seen: list[str] = []
    host = urlparse(origin).netloc

    def add(u: str):
        u = u.split("#")[0]
        if urlparse(u).netloc == host and PRODUCT_HINT.search(urlparse(u).path) and u not in seen:
            seen.append(u)
    for sm in (f"{origin}/sitemap.xml", f"{origin}/sitemap_products_1.xml", f"{origin}/product-sitemap.xml"):
        try:
            p = fetch(sm, accept="application/xml,text/xml,*/*")
        except FetchError:
            continue
        if p.status != 200:
            continue
        locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", p.text)
        sub = [l for l in locs if l.endswith(".xml") and "product" in l.lower()]
        for l in (sub[:1] if sub else []):
            try:
                q = fetch(l, accept="application/xml,text/xml,*/*")
                locs += re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", q.text)
            except FetchError:
                pass
        for l in locs:
            add(l)
        if len(seen) >= limit:
            break
    if len(seen) < limit:
        soup = BeautifulSoup(home.text, "lxml")
        for a in soup.find_all("a", href=True):
            add(urljoin(origin + "/", a["href"]))
    return seen[:limit]


def jsonld_product(html: str) -> dict | None:
    soup = BeautifulSoup(html, "lxml")
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(s.string or "")
        except ValueError:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            d = stack.pop()
            if isinstance(d, dict):
                t = d.get("@type")
                if t == "Product" or (isinstance(t, list) and "Product" in t):
                    return d
                stack.extend(v for v in d.values() if isinstance(v, (dict, list)))
            elif isinstance(d, list):
                stack.extend(d)
    return None

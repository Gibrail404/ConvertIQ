"""Read a store's public product catalog without any login.

Shopify exposes /products.json, WooCommerce exposes /wp-json/wc/store/v1/products, Magento exposes /graphql. For other platforms we fall back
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


def shopify_product(p: dict, origin: str) -> Product:
    variants = p.get("variants") or []
    prices = [float(v["price"]) for v in variants if v.get("price") not in (None, "")]
    opts = {o.get("name"): o.get("values") for o in (p.get("options") or []) if isinstance(o, dict) and o.get("name") and o.get("name") != "Title"}
    tags = p.get("tags")
    tag_list = [t.strip() for t in tags.split(",") if t.strip()] if isinstance(tags, str) else (tags or [])
    return Product(title=p.get("title", ""), url=f"{origin}/products/{p.get('handle', '')}", price=min(prices) if prices else None,
                   images=len(p.get("images") or []), image=_first_image(p.get("images")), description_words=_words(p.get("body_html", "")),
                   in_stock=any(v.get("available") for v in variants) if variants else None, variants=len(variants) or 1, source="shopify products.json",
                   extra={"vendor": p.get("vendor"), "type": p.get("product_type"), "tags": tags, "tag_list": tag_list, "options": opts, "handle": p.get("handle", "")})


def shopify_products(origin: str, limit: int = 250) -> list[Product]:
    data = _json(f"{origin}/products.json?limit={min(limit, 250)}")
    return [shopify_product(p, origin) for p in (data or {}).get("products", [])[:limit]]


def woo_product(p: dict) -> Product:
    pr = p.get("prices") or {}
    minor = int(pr.get("currency_minor_unit", 2) or 2)
    try:
        price = int(pr.get("price")) / (10 ** minor)
    except (TypeError, ValueError):
        price = None
    rating = p.get("average_rating")
    attrs = {a.get("name"): [t.get("name") for t in (a.get("terms") or [])] for a in (p.get("attributes") or []) if isinstance(a, dict) and a.get("name")}
    return Product(title=p.get("name", ""), url=p.get("permalink", ""), price=price, currency=pr.get("currency_code"),
                   images=len(p.get("images") or []), image=_first_image(p.get("images")), description_words=_words((p.get("description") or "") + " " + (p.get("short_description") or "")),
                   in_stock=p.get("is_in_stock"), variants=max(1, len(p.get("variations") or [])),
                   rating=float(rating) if rating not in (None, "", "0") else None, reviews=p.get("review_count"), source="woocommerce store api",
                   extra={"handle": p.get("slug", ""), "options": attrs, "categories": [{"slug": c.get("slug"), "name": c.get("name")} for c in (p.get("categories") or []) if isinstance(c, dict)]})


def woo_products(origin: str, limit: int = 100) -> list[Product]:
    data = _json(f"{origin}/wp-json/wc/store/v1/products?per_page={min(limit, 100)}")
    return [woo_product(p) for p in (data if isinstance(data, list) else [])]


_MAGENTO_Q = ('{ products(filter:{category_id:{eq:"2"}}, pageSize:%d){ items{ name url_key url_suffix stock_status rating_summary review_count '
              'small_image{url} media_gallery{url} description{html} short_description{html} '
              'price_range{minimum_price{final_price{value currency}}} } } }')


def magento_products(origin: str, limit: int = 100) -> list[Product]:
    """Magento (including PWA Studio storefronts) exposes a public GraphQL catalog at /graphql; read-only GET."""
    from urllib.parse import quote
    data = _json(f"{origin}/graphql?query={quote(_MAGENTO_Q % min(limit, 100))}")
    items = (((data or {}).get("data") or {}).get("products") or {}).get("items") or []
    out: list[Product] = []
    for p in items:
        price = (((p.get("price_range") or {}).get("minimum_price") or {}).get("final_price")) or {}
        try:
            val = float(price.get("value")) if price.get("value") is not None else None
        except (TypeError, ValueError):
            val = None
        rs = p.get("rating_summary")
        gallery = [g.get("url") for g in (p.get("media_gallery") or []) if isinstance(g, dict) and g.get("url")]
        img = ((p.get("small_image") or {}).get("url")) or (gallery[0] if gallery else None)
        desc = ((p.get("description") or {}).get("html") or "") + " " + ((p.get("short_description") or {}).get("html") or "")
        out.append(Product(title=p.get("name", ""), url=f"{origin}/{p.get('url_key', '')}{p.get('url_suffix') or ''}", price=val, currency=price.get("currency"),
                           images=len(gallery) or (1 if img else 0), image=img, description_words=_words(desc),
                           in_stock=(p.get("stock_status") == "IN_STOCK") if p.get("stock_status") else None,
                           rating=(float(rs) / 20.0) if rs else None, reviews=p.get("review_count"), source="magento graphql"))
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

"""Read-only platform connectors: recent orders and revenue from Shopify Admin API and WooCommerce REST.

These need a key the store owner creates (Shopify custom app token with read_orders, or WooCommerce read-only API keys).
Secrets are encrypted at rest and never returned by the API. Only GET requests are ever made.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any
from urllib.parse import urlparse

import httpx

from .safefetch import FetchError, check_url, UA

SHOP_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}\.myshopify\.com$")


def _get(url: str, headers: dict[str, str] | None = None, auth: tuple[str, str] | None = None) -> Any:
    check_url(url)
    try:
        r = httpx.get(url, headers={"User-Agent": UA, "Accept": "application/json", **(headers or {})}, auth=auth, timeout=15, follow_redirects=False)
    except httpx.HTTPError as e:
        raise FetchError(f"Could not reach the store API: {type(e).__name__}.") from None
    if r.status_code in (401, 403):
        raise FetchError("The platform refused the key. Check that it is correct and allowed to read orders.")
    if r.status_code == 404:
        raise FetchError("The store API was not found at that address.")
    if r.status_code >= 400:
        raise FetchError(f"The store API answered with HTTP {r.status_code}.")
    try:
        return r.json()
    except ValueError:
        raise FetchError("The store API did not return data we can read.") from None


def since_iso(days: int) -> str:
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def shopify_summary(shop: str, token: str, days: int = 30) -> dict[str, Any]:
    shop = shop.strip().lower().removeprefix("https://").rstrip("/")
    if not SHOP_RE.match(shop):
        raise FetchError("Enter the store's myshopify.com address, for example my-store.myshopify.com.")
    h = {"X-Shopify-Access-Token": token}
    base = f"https://{shop}/admin/api/2024-10"
    orders = _get(f"{base}/orders.json?status=any&limit=250&created_at_min={since_iso(days)}&fields=id,total_price,currency,created_at", h).get("orders", [])
    products = _get(f"{base}/products/count.json", h).get("count")
    return {"orders": len(orders), "revenue": round(sum(float(o.get("total_price") or 0) for o in orders), 2), "currency": (orders[0].get("currency") if orders else None), "products": products, "days": days, "capped": len(orders) >= 250}


def woo_summary(url: str, key: str, secret: str, days: int = 30) -> dict[str, Any]:
    host = urlparse(url if "://" in url else "https://" + url)
    base = f"{host.scheme}://{host.netloc}"
    orders = _get(f"{base}/wp-json/wc/v3/orders?per_page=100&after={since_iso(days)}&status=completed,processing", auth=(key, secret))
    products = _get(f"{base}/wp-json/wc/v3/products?per_page=1", auth=(key, secret))
    return {"orders": len(orders), "revenue": round(sum(float(o.get("total") or 0) for o in orders), 2), "currency": (orders[0].get("currency") if orders else None), "products": None if not isinstance(products, list) else "available", "days": days, "capped": len(orders) >= 100}

"""Detect which e-commerce platform a store runs on, from what its home page and headers show."""
from __future__ import annotations

from dataclasses import dataclass, field

SIGNALS: dict[str, list[tuple[str, str]]] = {
    "shopify": [("cdn.shopify.com", "html"), ("Shopify.theme", "html"), ("myshopify.com", "html"), ("/cdn/shop/", "html"), ("x-shopid", "header"), ("x-shopify-stage", "header")],
    "woocommerce": [("wp-content/plugins/woocommerce", "html"), ("woocommerce", "html"), ("generator\" content=\"WooCommerce", "html"), ("wc-ajax", "html")],
    "bigcommerce": [("cdn11.bigcommerce.com", "html"), ("bigcommerce.com", "html")],
    "magento": [("Magento_", "html"), ("/static/version", "html"), ("mage/cookies", "html"), ("x-magento", "header"), ("RootCmp_", "html"), ("data-media-backend", "html"), ("/media/catalog/product", "html"), ("pwa-studio", "html")],
    "wix": [("wixstatic.com", "html"), ("x-wix-request-id", "header")],
    "squarespace": [("static1.squarespace.com", "html"), ("squarespace-cdn.com", "html")],
    "prestashop": [("prestashop", "html")],
}
LABEL = {"shopify": "Shopify", "woocommerce": "WooCommerce", "bigcommerce": "BigCommerce", "magento": "Magento", "wix": "Wix", "squarespace": "Squarespace", "prestashop": "PrestaShop", "wordpress": "WordPress (no store plugin found)", "unknown": "Unknown platform"}


@dataclass
class Detection:
    platform: str = "unknown"
    label: str = "Unknown platform"
    signals: list[str] = field(default_factory=list)


def detect(html: str, headers: dict[str, str]) -> Detection:
    low = html.lower()
    hdr = {k.lower() for k in headers}
    best, best_hits = "unknown", []
    for plat, sigs in SIGNALS.items():
        hits = [s for s, where in sigs if (where == "html" and s.lower() in low) or (where == "header" and s.lower() in hdr)]
        if plat == "woocommerce" and hits == ["woocommerce"]:
            hits = []          # the bare word alone is too weak (blog posts mention it)
        if len(hits) > len(best_hits):
            best, best_hits = plat, hits
    if best == "unknown" and "wp-content" in low:
        best, best_hits = "wordpress", ["wp-content"]
    return Detection(best, LABEL.get(best, best), best_hits)

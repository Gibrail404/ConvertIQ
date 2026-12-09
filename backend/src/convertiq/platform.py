"""Detect which e-commerce platform a store runs on, from what its home page and headers show."""
from __future__ import annotations

from dataclasses import dataclass, field

SIGNALS: dict[str, list[tuple[str, str]]] = {
    "shopify": [("cdn.shopify.com", "html"), ("Shopify.theme", "html"), ("myshopify.com", "html"), ("/cdn/shop/", "html"), ("x-shopid", "header"), ("x-shopify-stage", "header")],
    "woocommerce": [("wp-content/plugins/woocommerce", "html"), ("woocommerce", "html"), ("generator\" content=\"WooCommerce", "html"), ("wc-ajax", "html")],
    "bigcommerce": [("cdn11.bigcommerce.com", "html"), ("bigcommerce.com", "html")],
    "magento": [("Magento_", "html"), ("/static/version", "html"), ("mage/cookies", "html"), ("x-magento", "header"), ("RootCmp_", "html"), ("data-media-backend", "html"), ("pwa-studio", "html")],
    "wix": [("wixstatic.com", "html"), ("x-wix-request-id", "header")],
    "squarespace": [("static1.squarespace.com", "html"), ("squarespace-cdn.com", "html")],
    "prestashop": [("prestashop", "html")],
    "salesforce": [("demandware", "html"), ("dwanalytics", "html"), ("/on/demandware.store", "html"), ("salesforce commerce", "html")],
    "sap": [("hybris", "html"), ("spartacus", "html"), ("/_ui/responsive", "html"), ("sap commerce", "html")],
    "vtex": [("vtex", "html"), ("vteximg", "html"), ("x-vtex-", "headervalue")],
    "shopware": [("shopware", "html"), ("sw-context-token", "html")],
    "opencart": [("catalog/view/theme", "html"), ("route=product/product", "html")],
    "webflow": [("data-wf-page", "html"), ("webflow.com", "html")],
    "ecwid": [("ecwid", "html")],
    "shoplazza": [("shoplazza", "html")],
    "shopline": [("shopline", "html")],
    "nopcommerce": [("nopcommerce", "html")],
    "commercetools": [("commercetools", "html")],
    "godaddy": [("wsimg.com", "html")],
    "weebly": [("weebly.com", "html")],
    "drupal": [("drupal-settings-json", "html"), ("x-drupal-cache", "header")],
    "craft": [("craftcms", "html"), ("x-powered-by: craft", "headervalue")],
}
LABEL = {"shopify": "Shopify", "woocommerce": "WooCommerce", "bigcommerce": "BigCommerce", "magento": "Magento", "wix": "Wix", "squarespace": "Squarespace", "prestashop": "PrestaShop",
         "wordpress": "WordPress", "salesforce": "Salesforce Commerce Cloud", "sap": "SAP Commerce", "vtex": "VTEX", "shopware": "Shopware", "opencart": "OpenCart", "webflow": "Webflow",
         "ecwid": "Ecwid", "shoplazza": "Shoplazza", "shopline": "Shopline", "nopcommerce": "nopCommerce", "commercetools": "commercetools", "godaddy": "GoDaddy Websites", "weebly": "Weebly",
         "drupal": "Drupal", "craft": "Craft CMS", "custom": "Custom store"}
# front-end frameworks: when no commerce platform shows, a store is still identified as custom-built on one of these
FRAMEWORKS = [("Next.js", ("__next_data__", "/_next/static", "x-powered-by: next.js")), ("Nuxt", ("__nuxt", "/_nuxt/")), ("Gatsby", ("___gatsby", "gatsby-")), ("Remix", ("__remixcontext",)),
              ("Astro", ("astro-island", "/_astro/")), ("Angular", ("ng-version",)), ("Vue", ("data-v-app", "vue.runtime", "__vue")), ("React", ("data-reactroot", "react-dom", "id=\"root\"")),
              ("Laravel", ("laravel_session", "x-powered-by: php")), ("Django", ("csrfmiddlewaretoken",)), ("Rails", ("csrf-param", "x-runtime")), ("ASP.NET", ("__viewstate", "x-aspnet-version", "x-powered-by: asp.net"))]


@dataclass
class Detection:
    platform: str = "custom"
    label: str = "Custom store"
    signals: list[str] = field(default_factory=list)


def detect(html: str, headers: dict[str, str]) -> Detection:
    """Always names something: a known platform, WordPress, or a custom-built store with its front-end framework when it can be seen."""
    low = html.lower()
    hdr = {k.lower() for k in headers}
    hdr_text = "\n".join(f"{k.lower()}: {v}".lower() for k, v in headers.items())
    best, best_hits = "custom", []
    for plat, sigs in SIGNALS.items():
        hits = [s for s, where in sigs if (where == "html" and s.lower() in low) or (where == "header" and s.lower() in hdr) or (where == "headervalue" and s.lower() in hdr_text)]
        if plat == "woocommerce" and hits == ["woocommerce"]:
            hits = []          # the bare word alone is too weak (blog posts mention it)
        if plat in ("vtex", "sap", "ecwid", "shopware", "shopline", "commercetools", "drupal", "craft") and len(hits) == 1 and hits[0] in ("vtex", "hybris", "ecwid", "shopware", "shopline", "commercetools"):
            hits = hits if low.count(hits[0]) >= 2 else []        # one stray mention (a blog post, a script name) is not enough
        if len(hits) > len(best_hits):
            best, best_hits = plat, hits
    if best == "custom" and "wp-content" in low:
        best, best_hits = "wordpress", ["wp-content"]
    if best == "custom":
        fw = next((n for n, keys in FRAMEWORKS if any(k in low or k in hdr_text for k in keys)), None)
        return Detection("custom", f"Custom store ({fw})" if fw else "Custom-built store", [fw] if fw else [])
    return Detection(best, LABEL.get(best, best.title()), best_hits)

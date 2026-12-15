"""Screenshots of public store pages, with where named elements sit, so the tour can point at the real thing.

Optional by design: the main API image has no browser. Capture runs where Playwright and Chromium are installed (see Dockerfile.capture);
everywhere else `available()` is false and the tour uses a drawn wireframe instead. Safety: only the store's own host, only if robots.txt allows
it, every sub-request re-checked against the public-address rule, one page at a time, 15 second cap, JPEG at modest size.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from .crawl import Crawler
from .safefetch import FetchError, check_url

ROLE_SELECTORS: dict[str, str] = {
    "price": "[itemprop=price], [class*=price]", "button": "button[name=add], [type=submit][class*=add], [class*=add-to-cart], [class*=add_to_cart], button[type=submit]",
    "title": "h1", "image": "[class*=product] img, main img", "description": "[class*=description], [itemprop=description]", "reviews": "[class*=review], [class*=rating]",
    "trust": "[class*=shipping], [class*=return], [class*=policy]", "header": "header", "collection": "[class*=collection] , [class*=grid], main", "filters": "[class*=filter], [class*=facet]",
    "seo": "h1", "page": "main",
}
VIEWPORTS = {"desktop": (1280, 860), "mobile": (390, 780)}


class CaptureUnavailable(Exception):
    pass


def available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except Exception:
        return False


def _fractions(box: dict[str, float], w: int, h: int) -> dict[str, float] | None:
    if not box or box["width"] < 4 or box["height"] < 4 or box["y"] >= h or box["x"] >= w or box["y"] + box["height"] <= 0:
        return None
    x, y = max(0.0, box["x"]), max(0.0, box["y"])
    return {"x": round(x / w, 4), "y": round(y / h, 4), "w": round(min(box["width"], w - x) / w, 4), "h": round(min(box["height"], h - y) / h, 4)}


def capture(url: str, viewport: str = "desktop", roles: list[str] | None = None) -> dict[str, Any]:
    """Returns {image: jpeg bytes, width, height, elements: {role: {x,y,w,h}}}. Raises CaptureUnavailable or FetchError."""
    if not available():
        raise CaptureUnavailable("This server has no browser installed.")
    check_url(url)
    origin = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    c = Crawler(origin)
    c.load_robots()
    if not c.robots.can(url):
        raise FetchError("robots.txt does not allow reading that page.")
    from playwright.sync_api import sync_playwright
    w, h = VIEWPORTS.get(viewport, VIEWPORTS["desktop"])
    host = urlparse(url).netloc.removeprefix("www.")
    with sync_playwright() as p:
        import os
        exe = os.environ.get("CONVERTIQ_CHROMIUM_PATH") or None          # optional: a Chromium already on the machine
        b = p.chromium.launch(args=["--no-sandbox"], executable_path=exe)
        try:
            ctx = b.new_context(viewport={"width": w, "height": h}, user_agent="ConvertIQ-capture/1.0 (+store review)", java_script_enabled=True)
            page = ctx.new_page()

            def gate(route):
                try:
                    check_url(route.request.url)
                    route.continue_()
                except FetchError:
                    route.abort()
            page.route("**/*", gate)
            page.goto(url, wait_until="load", timeout=15000)
            if urlparse(page.url).netloc.removeprefix("www.") != host:
                raise FetchError("The page redirected to another site.")
            page.wait_for_timeout(600)
            elements: dict[str, Any] = {}
            for role in roles or list(ROLE_SELECTORS):
                sel = ROLE_SELECTORS.get(role)
                if not sel:
                    continue
                loc = page.locator(sel)
                if loc.count() >= 1 and loc.first.is_visible():
                    f = _fractions(loc.first.bounding_box() or {}, w, h)
                    if f:
                        elements[role] = f
            img = page.screenshot(type="jpeg", quality=68, full_page=False)
            return {"image": img, "width": w, "height": h, "elements": elements}
        finally:
            b.close()

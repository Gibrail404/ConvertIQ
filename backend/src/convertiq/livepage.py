"""The store's real page, made safe to show inside the tour.

Fetches the public HTML with the SSRF-safe fetcher (public addresses only, robots.txt respected), removes everything that could run or navigate
(scripts, frames, event handlers, javascript: links, meta refresh), points relative links at the store so its own CSS and photos load, and hides
popups. The result is shown in a sandboxed iframe with no scripts, so what the owner sees is the store's real layout, photos and prices.
Pages that only draw their content with JavaScript come back nearly empty; `usable` says so and the tour falls back to a screenshot or a drawing.
"""
from __future__ import annotations

import re
import time
from typing import Any
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from .crawl import Crawler
from .safefetch import FetchError, check_url, fetch

MAX_HTML = 1_800_000
TTL = 600
_cache: dict[str, tuple[float, dict[str, Any]]] = {}
HIDE = ("[role=dialog],[aria-modal=true],[class*=popup],[class*=modal],[class*=cookie],[id*=cookie],[class*=newsletter],[class*=klaviyo],[class*=drawer][class*=open],"
        "[class*=announcement-bar] button,[id*=shopify-section-popup],.needsclick{display:none!important}"
        "html{scroll-behavior:smooth!important}*{animation:none!important}body{overflow:auto!important;pointer-events:none}")
CSP = "default-src 'none'; img-src https: http: data:; style-src 'unsafe-inline' https: http:; font-src https: http: data:; media-src https: http:"
DROP_REL = {"preload", "modulepreload", "prefetch", "dns-prefetch", "preconnect", "manifest"}


def same_site(url: str, store_url: str) -> bool:
    host = lambda u: (urlparse(u).netloc or "").lower().removeprefix("www.")   # noqa: E731
    return bool(host(url)) and host(url) == host(store_url)


def sanitize(html: str, base_url: str) -> tuple[str, int]:
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "noscript", "iframe", "object", "embed", "base", "frame", "frameset", "audio", "video"]):
        t.decompose()
    for t in soup.find_all("meta"):
        if (t.get("http-equiv") or "").lower() in ("refresh", "content-security-policy"):
            t.decompose()
    for t in soup.find_all("link"):
        rel = {r.lower() for r in (t.get("rel") or [])}
        if rel & DROP_REL:
            t.decompose()
    for t in soup.find_all(True):
        for a in list(t.attrs):
            if a.lower().startswith("on") or a.lower() in ("srcdoc", "formaction"):
                del t.attrs[a]
        for a in ("href", "src", "action"):
            v = t.get(a)
            if isinstance(v, str) and re.match(r"\s*(javascript|vbscript|data:text/html)", v, re.I):
                t[a] = "#"
        if t.name == "img":                                    # lazy-loaded photos: promote the real address
            for lazy, real in (("data-src", "src"), ("data-srcset", "srcset"), ("data-original", "src")):
                if t.get(lazy):
                    t[real] = t[lazy]
            t.attrs.pop("loading", None)
        if t.name == "form":
            t["action"] = "#"
    head = soup.head or soup.new_tag("head")
    if not soup.head:
        (soup.html or soup).insert(0, head)
    head.insert(0, soup.new_tag("base", href=base_url, target="_blank"))
    head.insert(0, soup.new_tag("meta", attrs={"http-equiv": "Content-Security-Policy", "content": CSP}))
    st = soup.new_tag("style"); st.string = HIDE
    head.append(st)
    text_len = len((soup.body or soup).get_text(" ", strip=True))
    return str(soup), text_len


def render(url: str) -> dict[str, Any]:
    now = time.time()
    hit = _cache.get(url)
    if hit and now - hit[0] < TTL:
        return hit[1]
    check_url(url)
    origin = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    c = Crawler(origin)
    c.load_robots()
    if not c.robots.can(url):
        raise FetchError("robots.txt does not allow reading that page.")
    p = fetch(url)
    if p.status >= 400:
        raise FetchError(f"The page answered {p.status}.")
    html, n = sanitize(p.text, p.url)
    html = html[:MAX_HTML] if len(html) <= MAX_HTML else html[:MAX_HTML]
    out = {"html": html, "url": p.url, "text_len": n, "usable": n >= 300}
    if len(_cache) > 40:
        _cache.pop(next(iter(_cache)))
    _cache[url] = (now, out)
    return out

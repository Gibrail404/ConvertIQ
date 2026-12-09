"""Static preview of a suggested change on a real store page, with no install needed.

The page is fetched through the SSRF-safe fetcher, stripped of scripts and event handlers, given a <base> so its
CSS and images load, and the change is applied to the HTML (never in a browser). It is served with a CSP that disables
scripts and sandboxes the document, so a third-party page can never run code on our origin.
"""
from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup

from .safefetch import fetch

ACTIONS = ("text", "html", "hide", "css", "append")
MAX_VALUE = 2000


def sanitize_html(html: str) -> str:
    soup = BeautifulSoup(html or "", "lxml")
    for t in soup(["script", "style", "iframe", "object", "embed", "link", "meta", "base", "form"]):
        t.decompose()
    for el in soup.find_all(True):
        for a in list(el.attrs):
            v = el.attrs[a]
            v = " ".join(v) if isinstance(v, list) else str(v)
            if a.lower().startswith("on") or (a.lower() in ("href", "src", "xlink:href", "action") and re.match(r"\s*(javascript|data):", v, re.I)):
                del el.attrs[a]
    body = soup.body
    return "".join(str(c) for c in body.children) if body else ""


def valid_change(ch: Any) -> dict[str, Any] | None:
    if not isinstance(ch, dict):
        return None
    sel, act, val = str(ch.get("selector", "")).strip(), ch.get("action"), str(ch.get("value", ""))[:MAX_VALUE]
    if not sel or len(sel) > 200 or act not in ACTIONS or (act != "hide" and not val):
        return None
    if act in ("html", "append"):
        val = sanitize_html(val)
    return {"selector": sel, "action": act, "value": val, "page_url": str(ch.get("page_url", ""))}


_SHOW = re.compile(r"^(?:(?:sm|md|lg|xl|2xl):)?(?:block|flex|grid|inline|inline-block|inline-flex|contents|table)$")
_HIDE = re.compile(r"^(?:(?:sm|md|lg|xl|2xl):)?(?:hidden|invisible|sr-only|opacity-0)$")


def likely_visible(el) -> bool:
    """Best guess, from markup alone, that an element shows on a desktop screen (the preview renders at 1280px).
    Rejects hidden attributes, inline display:none, aria-hidden, and Tailwind-style classes: `hidden` without a
    breakpoint show-class, or `md:hidden` / `lg:hidden` (hidden on desktop)."""
    node = el
    while node is not None and getattr(node, "name", None) and node.name not in ("[document]", "html"):
        if node.has_attr("hidden") or node.get("aria-hidden") == "true" or node.name in ("template", "dialog"):
            return False
        if re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", node.get("style", "") or "", re.I):
            return False
        cls = node.get("class") or []
        if any(c in ("sr-only", "invisible") for c in cls):
            return False
        if "hidden" in cls and not any(_SHOW.match(c) and ":" in c for c in cls):
            return False
        if any(c in ("sm:hidden", "md:hidden", "lg:hidden", "xl:hidden") for c in cls):
            return False
        node = node.parent
    return True


def pick(soup: BeautifulSoup, selector: str):
    """First element matching the selector that is likely visible, else None."""
    try:
        return next((e for e in soup.select(selector) if likely_visible(e)), None)
    except Exception:
        return None


def apply_change(soup: BeautifulSoup, ch: dict[str, Any]) -> bool:
    el = pick(soup, ch["selector"])
    if el is None:
        return False
    act, val = ch["action"], ch.get("value", "")
    if act == "text":
        el.string = val
    elif act == "html":
        el.clear(); el.append(BeautifulSoup(val, "lxml").body or "")
    elif act == "append":
        el.append(BeautifulSoup(val, "lxml").body or "")
    elif act == "hide":
        el["style"] = (el.get("style", "") + ";display:none").strip(";")
    elif act == "css":
        el["style"] = (el.get("style", "") + ";" + val).strip(";")
    el["data-ciq-changed"] = "1"
    el["id"] = "ciq-change"
    return True


def selector_matches(page_url: str, selector: str) -> bool:
    try:
        pg = fetch(page_url)
        return pg.status == 200 and pick(BeautifulSoup(pg.text, "lxml"), selector) is not None
    except Exception:
        return False


def render(page_url: str, change: dict[str, Any] | None, view: str, self_url: str = "") -> str:
    pg = fetch(page_url)
    soup = BeautifulSoup(pg.text, "lxml")
    for t in soup(["script", "noscript", "iframe", "object", "embed", "base"]):
        t.decompose()
    for el in soup.find_all(True):
        for a in list(el.attrs):
            if a.lower().startswith("on"):
                del el.attrs[a]
    head = soup.head or soup.new_tag("head")
    if soup.head is None and soup.html is not None:
        soup.html.insert(0, head)
    base = soup.new_tag("base", href=pg.url)
    head.insert(0, base)
    changed = bool(change) and view == "after" and apply_change(soup, change)
    located = changed
    if change and view == "before":            # same spot, unchanged, so Before and After jump to the same place
        el = pick(soup, change["selector"])
        if el is not None:
            el["id"] = "ciq-change"; el["data-ciq-spot"] = "1"; located = True
    style = soup.new_tag("style")
    style.string = ("html{scroll-behavior:smooth}#ciq-change{scroll-margin-top:35vh}[data-ciq-changed]{outline:3px solid #0d8f7a!important;outline-offset:3px}"
                    "[data-ciq-spot]{outline:3px dashed #64748b!important;outline-offset:3px}"
                    "#ciq-change:target{animation:ciqpulse 1.2s ease-in-out 2}"
                    "@keyframes ciqpulse{50%{outline-width:8px;background-color:rgba(13,143,122,.18)}}"
                    "a{pointer-events:none}a.ciq-jump{pointer-events:auto}")
    head.append(style)
    if located and soup.body is not None:
        jump = soup.new_tag("a", href=self_url.split("#")[0] + "#ciq-change", attrs={"class": "ciq-jump"},
                            style="position:fixed;z-index:99999;right:14px;bottom:14px;background:#0d8f7a;color:#fff;font:700 14px system-ui;padding:10px 16px;border-radius:999px;text-decoration:none;box-shadow:0 4px 14px rgba(0,0,0,.3);cursor:pointer")
        jump.string = "Go to the change \u2193"
        soup.body.append(jump)
    if changed and soup.body is not None:
        tag = soup.new_tag("div", style="position:fixed;z-index:99999;left:12px;bottom:12px;background:#0d8f7a;color:#fff;font:600 13px system-ui;padding:6px 12px;border-radius:999px")
        tag.string = "After: suggested change highlighted"
        soup.body.append(tag)
    elif view == "before" and soup.body is not None:
        tag = soup.new_tag("div", style="position:fixed;z-index:99999;left:12px;bottom:12px;background:#334155;color:#fff;font:600 13px system-ui;padding:6px 12px;border-radius:999px")
        tag.string = "Before: the page as it is today"
        soup.body.append(tag)
    return str(soup)

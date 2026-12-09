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


def apply_change(soup: BeautifulSoup, ch: dict[str, Any]) -> bool:
    try:
        el = soup.select_one(ch["selector"])
    except Exception:
        return False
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
        return pg.status == 200 and BeautifulSoup(pg.text, "lxml").select_one(selector) is not None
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
        try:
            el = soup.select_one(change["selector"])
        except Exception:
            el = None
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

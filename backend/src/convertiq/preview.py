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


def describe_change(html: str, ch: dict[str, Any]) -> dict[str, Any] | None:
    """What the change really does on this page, measured by applying it: the element's text before and after.
    Returns None when the selector reaches no visible element, so a suggestion with no real target never gets a preview."""
    el = pick(BeautifulSoup(html, "lxml"), ch["selector"])
    if el is None:
        return None
    after_soup = BeautifulSoup(html, "lxml")
    if not apply_change(after_soup, ch):
        return None
    changed = after_soup.find(id="ciq-change")
    act = ch["action"]
    after = "(hidden)" if act == "hide" else "(restyled, same text)" if act == "css" else (changed.get_text(" ", strip=True) if changed else "")
    return {"selector": ch["selector"], "action": act, "before": el.get_text(" ", strip=True)[:200], "after": after[:300], "page_url": ch.get("page_url", "")}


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


# ---- Example placements -----------------------------------------------------------------------------------------
# When the agent gives no verified change (or the rule-based audit has none), every visual suggestion still gets an example
# placement so the owner can SEE where it would go. These carry change_kind="template": they are previews only and are
# never copied into a live experiment, because the wording is a placeholder, not copy to ship.
_BOX = "margin-top:8px;padding:8px 12px;border-radius:8px;background:#e6f6f2;color:#0b5d4e;font:600 14px system-ui;line-height:1.4"
_TEXT_AFTER_TITLE = {
    "reviews": "\u2605\u2605\u2605\u2605\u2605 Review summary: star rating and review count appear here",
    "shipping": "Delivery line: free-shipping offer and delivery estimate appear here",
    "returns": "Returns line: return window and policy appear here",
    "trust": "Secure checkout, guarantee and payment badges appear here",
    "description": "Materials, fit, use and care details (60+ words) appear here",
    "stock_clarity": "Stock status (in stock, low stock) appears here",
    "images": "More angles and lifestyle images appear here",
    "price_clear": "Clear price, with any per-unit or total price, appears here",
}
_BUTTON_TEXT = re.compile(r"add to (cart|bag|basket)|buy now|add to trolley", re.I)


def _sel(el) -> str:
    if el.get("id"):
        return f"#{el['id']}"
    cls = [c for c in (el.get("class") or []) if re.fullmatch(r"[A-Za-z][\w-]*", c)][:2]
    return el.name + "".join("." + c for c in cls)


def default_changes(check_ids: list[str], page_urls: list[str]) -> dict[str, dict[str, Any]]:
    """Example placement per check id, built on the first readable page that has a visible title. Checks with no visual change are left out."""
    for url in page_urls[:3]:
        try:
            pg = fetch(url)
            if pg.status != 200:
                continue
            soup = BeautifulSoup(pg.text, "lxml")
        except Exception:
            continue
        h1 = pick(soup, "h1") or pick(soup, "h2") or pick(soup, "main") or pick(soup, "body")      # the product title, else the nearest visible block
        if h1 is None:
            continue
        out: dict[str, dict[str, Any]] = {}
        for cid in set(check_ids):
            ch = None
            if cid in _TEXT_AFTER_TITLE:
                ch = {"selector": _sel(h1), "action": "append", "value": f'<div style="{_BOX}">\u2726 {_TEXT_AFTER_TITLE[cid]}</div>', "page_url": url}
            elif cid == "cta":
                btn = next((b for b in soup.select("button, [type=submit]") if _BUTTON_TEXT.search(b.get_text(" ", strip=True) or b.get("value", "")) and pick(soup, _sel(b)) is b), None)
                if btn is not None:
                    ch = {"selector": _sel(btn), "action": "css", "value": "background:#0d8f7a;color:#fff;font-size:1.1em;padding:14px 24px;border-radius:8px;width:100%", "page_url": url}
            ok = valid_change(ch) if ch and pick(soup, ch["selector"]) is not None else None
            if ok:
                out[cid] = {**ok, "page_url": url}
        return out
    return {}

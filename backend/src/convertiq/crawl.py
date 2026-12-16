"""Full store crawl: find the store's pages, read its whole public catalog and collections, and save them as a store graph.

Polite by design: it reads /robots.txt first (RFC 9309), waits between requests to the same host, stops at a time budget and
says so, and only touches public pages through the SSRF-safe fetcher. Each stage rewrites its own rows for the run in one
transaction, so running a job twice never duplicates anything.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

from sqlalchemy import delete, select

from . import catalog as cat
from .config import get_settings
from .db import CrawlRun, PageSignal, Store, StoreCollection, StoreEdge, StorePage, StoreProduct, now
from .platform import detect
from .safefetch import UA, FetchError, Page, fetch

AGENT = "ConvertIQ-Auditor"
MAX_PRODUCTS = 2000
MAX_COLLECTIONS_WITH_MEMBERS = 40
MAX_MEMBERS_PER_COLLECTION = 1000
MAX_SITEMAPS, MAX_SITEMAP_URLS = 15, 5000
KEEP_RUNS = 3

_last_hit: dict[str, float] = {}
_hit_lock = threading.Lock()


class BudgetExceeded(Exception):
    pass


class Blocked(Exception):
    pass


def _polite_wait(host: str, delay: float) -> None:
    """At least `delay` seconds between two requests to the same host, across all crawls in this process."""
    with _hit_lock:
        t = time.monotonic()
        nxt = _last_hit.get(host, 0.0) + delay
        _last_hit[host] = max(t, nxt)
    if nxt > t:
        time.sleep(nxt - t)


@dataclass
class Robots:
    status: str = "unknown"            # allowed (file read) | absent (4xx) | unreachable (5xx or network: treated as closed) 
    parser: RobotFileParser | None = None
    sitemaps: list[str] = field(default_factory=list)

    def can(self, url: str) -> bool:
        if self.status == "unreachable":
            return False
        return True if self.parser is None else self.parser.can_fetch(AGENT, url)


class Crawler:
    def __init__(self, origin: str, delay: float = 0.25, budget: float = 240.0, beat: Callable[[], None] | None = None):
        self.origin, self.host = origin, urlparse(origin).netloc
        self.delay, self.deadline, self.beat = delay, time.monotonic() + budget, beat
        self.requests, self.skipped_by_robots = 0, 0
        self.robots = Robots()
        self._last_beat = time.monotonic()

    def load_robots(self) -> None:
        try:
            pg = fetch(f"{self.origin}/robots.txt", accept="text/plain,*/*")
        except FetchError:
            self.robots.status = "unreachable"
            return
        if pg.status >= 500:
            self.robots.status = "unreachable"
        elif pg.status >= 400 or not pg.text.strip():
            self.robots.status = "absent"
        else:
            rp = RobotFileParser()
            rp.parse(pg.text.splitlines())
            self.robots = Robots("allowed", rp, rp.site_maps() or [])

    def get(self, url: str, accept: str | None = None) -> Page | None:
        """One polite request. None when robots.txt forbids it or the fetch failed; raises BudgetExceeded when time is up."""
        if time.monotonic() > self.deadline:
            raise BudgetExceeded()
        if not self.robots.can(url):
            self.skipped_by_robots += 1
            return None
        _polite_wait(self.host, self.delay)
        self.requests += 1
        if self.beat and time.monotonic() - self._last_beat > 30:
            self.beat()
            self._last_beat = time.monotonic()
        try:
            return fetch(url, accept=accept) if accept else fetch(url)
        except FetchError:
            return None

    def json(self, url: str) -> Any:
        pg = self.get(url, accept="application/json")
        if pg is None or pg.status != 200:
            return None
        try:
            return json.loads(pg.text)
        except ValueError:
            return None


# ---------- stage 1: find pages from the sitemap ----------
_PRODUCT_URL = re.compile(r"/(products?|p|item|dp)/[^/?#]+", re.I)
_COLLECTION_URL = re.compile(r"/(collections?|categor(y|ies)|product-category|c)/[^/?#]+", re.I)
_POLICY_URL = re.compile(r"/(policies|pages)/[^/]*(shipping|return|refund|privacy|terms|delivery|exchange)", re.I)


POLICY_PROBES = ("/policies/shipping-policy", "/policies/refund-policy", "/policies/return-policy", "/pages/shipping-policy", "/pages/shipping", "/pages/returns", "/pages/refund-policy", "/pages/return-policy", "/pages/shipping-and-returns", "/pages/returns-policy")


def probe_policies(c: "Crawler", pages: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Many stores (Shopify above all) keep policy pages out of the sitemap. Before anyone is told they are missing, look at the usual addresses."""
    if any(t == "policy" and re.search(r"ship|return|refund|deliver|exchange", u, re.I) for u, t in pages):
        return pages
    found = []
    for path in POLICY_PROBES:
        pg = c.get(c.origin + path)
        if pg is not None and pg.status == 200 and len(pg.text or "") > 400:
            found.append((c.origin + path, "policy"))
            if len(found) >= 2:
                break
    return pages + found


def classify(url: str) -> str:
    path = urlparse(url).path
    if _POLICY_URL.search(path):
        return "policy"
    if _COLLECTION_URL.search(path) and "/products/" not in path:
        return "collection"
    if _PRODUCT_URL.search(path):
        return "product"
    return "other"


def discover(c: Crawler) -> list[tuple[str, str]]:
    seeds = c.robots.sitemaps or [f"{c.origin}/sitemap.xml"]
    seen_maps: set[str] = set()
    urls: dict[str, str] = {}
    queue = list(seeds)
    while queue and len(seen_maps) < MAX_SITEMAPS and len(urls) < MAX_SITEMAP_URLS:
        sm = queue.pop(0)
        if sm in seen_maps or urlparse(sm).netloc.removeprefix("www.") != c.host.removeprefix("www."):
            continue
        seen_maps.add(sm)
        pg = c.get(sm, accept="application/xml,text/xml,*/*")
        if pg is None or pg.status != 200:
            continue
        locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", pg.text)
        if "<sitemapindex" in pg.text[:2000].lower():
            queue.extend(l for l in locs if l not in seen_maps)
            continue
        for l in locs:
            if urlparse(l).netloc.removeprefix("www.") == c.host.removeprefix("www.") and len(urls) < MAX_SITEMAP_URLS:
                urls[l] = classify(l)
    return list(urls.items())


# ---------- stage 2: the catalog ----------
def _shopify_all(c: Crawler) -> list[cat.Product]:
    out: list[cat.Product] = []
    for page in range(1, MAX_PRODUCTS // 250 + 1):
        data = c.json(f"{c.origin}/products.json?limit=250&page={page}")
        items = (data or {}).get("products") or []
        out += [cat.shopify_product(p, c.origin) for p in items]
        if len(items) < 250:
            break
    return out


def _woo_all(c: Crawler) -> tuple[list[cat.Product], int | None]:
    out: list[cat.Product] = []
    total = None
    for page in range(1, MAX_PRODUCTS // 100 + 1):
        pg = c.get(f"{c.origin}/wp-json/wc/store/v1/products?per_page=100&page={page}", accept="application/json")
        if pg is None or pg.status != 200:
            break
        try:
            items = json.loads(pg.text)
        except ValueError:
            break
        if not isinstance(items, list):
            break
        if total is None and (pg.headers.get("x-wp-total") or "").isdigit():
            total = int(pg.headers["x-wp-total"])
        out += [cat.woo_product(p) for p in items]
        if len(items) < 100:
            break
    return out, total


def _jsonld_sample(c: Crawler, product_urls: list[str], limit: int = 40) -> list[cat.Product]:
    out = []
    for u in product_urls[:limit]:
        pg = c.get(u)
        if pg is None or pg.status != 200:
            continue
        ld = cat.jsonld_product(pg.text)
        if not ld:
            continue
        offers = ld.get("offers")
        offers = offers[0] if isinstance(offers, list) and offers else offers if isinstance(offers, dict) else {}
        try:
            price = float(offers.get("price")) if offers.get("price") not in (None, "") else None
        except (TypeError, ValueError):
            price = None
        imgs = ld.get("image")
        imgs = imgs if isinstance(imgs, list) else ([imgs] if imgs else [])
        out.append(cat.Product(title=str(ld.get("name", "")), url=u, price=price, currency=offers.get("priceCurrency"), images=len(imgs),
                               image=imgs[0] if imgs and isinstance(imgs[0], str) else None, description_words=cat._words(str(ld.get("description", ""))),
                               in_stock=("instock" in str(offers.get("availability", "")).lower()) if offers.get("availability") else None,
                               source="page json-ld", extra={"handle": urlparse(u).path.rstrip("/").split("/")[-1]}))
    return out


def read_catalog(c: Crawler, product_urls: list[str]) -> tuple[list[cat.Product], str, int | None]:
    """Try the platform catalogs in order of how cheap and complete they are; fall back to schema.org data on a sample of product pages."""
    p = _shopify_all(c)
    if p:
        return p, "shopify products.json", None
    p, total = _woo_all(c)
    if p:
        return p, "woocommerce store api", total
    p = cat.magento_products(c.origin) if c.robots.can(f"{c.origin}/graphql") else []
    if p:
        return p, "magento graphql", None
    p = _jsonld_sample(c, product_urls)
    return p, ("page json-ld (sample)" if p else "none"), None


# ---------- stage 3: collections and membership ----------
def read_collections(c: Crawler, products: list[cat.Product], source: str, page_urls: list[tuple[str, str]]) -> tuple[list[dict[str, Any]], list[tuple[str, str]], bool]:
    """Returns (collections, edges, membership_partial). An edge is (collection handle, product url)."""
    cols: list[dict[str, Any]] = []
    edges: set[tuple[str, str]] = set()
    partial = False
    if source.startswith("shopify"):
        for page in range(1, 6):
            data = c.json(f"{c.origin}/collections.json?limit=250&page={page}")
            items = (data or {}).get("collections") or []
            cols += [{"handle": i.get("handle", ""), "title": i.get("title", ""), "declared": i.get("products_count"), "url": f"{c.origin}/collections/{i.get('handle', '')}", "source": "shopify collections.json"} for i in items if i.get("handle")]
            if len(items) < 250:
                break
        ranked = sorted(cols, key=lambda x: -(x["declared"] or 0))
        for col in ranked[:MAX_COLLECTIONS_WITH_MEMBERS]:
            got = 0
            for page in range(1, MAX_MEMBERS_PER_COLLECTION // 250 + 1):
                data = c.json(f"{c.origin}/collections/{col['handle']}/products.json?limit=250&page={page}")
                items = (data or {}).get("products") or []
                for it in items:
                    edges.add((col["handle"], f"{c.origin}/products/{it.get('handle', '')}"))
                got += len(items)
                if len(items) < 250:
                    break
            if col["declared"] and got < col["declared"]:
                partial = True
        partial = partial or len(cols) > MAX_COLLECTIONS_WITH_MEMBERS
    elif source.startswith("woocommerce"):
        data = c.json(f"{c.origin}/wp-json/wc/store/v1/products/categories?per_page=100")
        for i in data if isinstance(data, list) else []:
            if i.get("slug"):
                cols.append({"handle": i["slug"], "title": i.get("name", ""), "declared": i.get("count"), "url": i.get("permalink", ""), "source": "woocommerce store api"})
        for p in products:
            for ccat in p.extra.get("categories", []):
                if ccat.get("slug"):
                    edges.add((ccat["slug"], p.url))
                    if not any(x["handle"] == ccat["slug"] for x in cols):
                        cols.append({"handle": ccat["slug"], "title": ccat.get("name", ""), "declared": None, "url": "", "source": "woocommerce product categories"})
    if not cols:                       # no platform API: collections known only from the sitemap, with no membership
        for url, typ in page_urls:
            if typ == "collection":
                h = urlparse(url).path.rstrip("/").split("/")[-1]
                if h and not any(x["handle"] == h for x in cols):
                    cols.append({"handle": h, "title": h.replace("-", " ").title(), "declared": None, "url": url, "source": "sitemap"})
        partial = bool(cols)
    return cols, sorted(edges), partial


# ---------- stage 4: what pages say about themselves (for SEO rules) ----------
MAX_SIGNAL_PRODUCTS, MAX_SIGNAL_COLLECTIONS, MAX_LINK_CHECKS = 30, 8, 25


def _spread(items: list[str], n: int) -> list[str]:
    """n items spread evenly across the list, so a sample is not just the first products."""
    if len(items) <= n:
        return items
    step = len(items) / n
    return [items[int(i * step)] for i in range(n)]


def collection_features(html: str) -> dict[str, bool]:
    """Does a collection page offer filters and sorting? A text heuristic over the page source: it can miss unusual themes, so the rule only fires when it finds none."""
    low = html.lower()
    return {"filters": any(k in low for k in ("filter.v.", "data-filter", "facet", 'class="filter', "class='filter", 'id="filter', "filters-form", "collection-filters")),
            "sort": any(k in low for k in ("sort_by", 'name="sort', "name='sort", "sort-by", "sortby", "data-sort"))}


def collect_signals(c: Crawler, pages: list[tuple[str, str]], product_urls: list[str], collection_urls: list[str]) -> list[dict[str, Any]]:
    from .analysis import parse_signal
    targets = [(c.origin + "/", "home")]
    targets += [(u, "collection") for u in _spread(collection_urls, MAX_SIGNAL_COLLECTIONS)]
    targets += [(u, "product") for u in _spread(product_urls, MAX_SIGNAL_PRODUCTS)]
    targets += [(u, "policy") for u in [u for u, t in pages if t == "policy"][:3]]
    out, seen = [], set()
    for u, t in targets:
        if u in seen:
            continue
        seen.add(u)
        pg = c.get(u)
        sig = parse_signal(u, t, pg, c.host)
        if t == "collection" and pg is not None and pg.status == 200:
            sig["features"] = collection_features(pg.text)
        out.append(sig)
    cand: dict[str, str] = {}
    for sig in out:
        for l in sig["links"]:
            if l not in seen and l not in cand:
                cand[l] = sig["url"]
    for l, src in list(cand.items())[:MAX_LINK_CHECKS]:
        sig = parse_signal(l, "linked", c.get(l), c.host)
        sig["found_on"], sig["links"] = src, []
        out.append(sig)
    return out


# ---------- the job ----------
def _replace(s, model, run_id: str, rows: list) -> None:
    s.execute(delete(model).where(model.run_id == run_id))
    s.add_all(rows)
    s.commit()


def run_crawl(payload: dict[str, Any], ctx) -> None:
    """Job handler. Safe to run twice: every stage replaces its own rows for this run."""
    run_id = payload["run_id"]
    with ctx.sm() as s:
        run = s.get(CrawlRun, run_id)
        st = s.get(Store, run.store_id) if run else None
        if not run or not st:
            return                                  # the store was deleted while the job waited
        run.status, run.stage, run.started, run.error = "running", "robots", run.started or now(), None
        s.commit()
        origin, store_id = st.url.rstrip("/"), st.id
    c = Crawler(origin, delay=float(payload.get("delay", get_settings().crawl_delay)), budget=float(payload.get("budget", 240.0)), beat=ctx.beat)
    stats: dict[str, Any] = {}
    try:
        c.load_robots()
        stats["robots"] = c.robots.status
        if c.robots.status == "unreachable":
            raise Blocked("The store's robots.txt could not be read reliably (server error), so the crawl stopped. Robots rules say to wait and try later.")
        if not c.robots.can(f"{origin}/"):
            raise Blocked("The store's robots.txt asks crawlers to stay out, so ConvertIQ did not crawl it.")
        budget_hit = False
        try:
            _stage(ctx, run_id, "pages", stats)
            pages = probe_policies(c, discover(c))
            with ctx.sm() as s:
                _replace(s, StorePage, run_id, [StorePage(store_id=store_id, run_id=run_id, url=u[:600], type=t) for u, t in pages])
            stats["pages_discovered"] = {t: sum(1 for _, x in pages if x == t) for t in ("product", "collection", "policy", "other")}
            _stage(ctx, run_id, "catalog", stats)
            products, source, declared = read_catalog(c, [u for u, t in pages if t == "product"])
            seen: set[str] = set()
            rows = []
            for p in products:
                if not p.url or p.url in seen:
                    continue
                seen.add(p.url)
                rows.append(StoreProduct(store_id=store_id, run_id=run_id, handle=str(p.extra.get("handle", ""))[:300], url=p.url[:600], title=p.title[:500], price=p.price, currency=p.currency,
                                         in_stock=p.in_stock, images=p.images, image=(p.image or None) and p.image[:600], variants=p.variants, description_words=p.description_words,
                                         vendor=(p.extra.get("vendor") or None), product_type=(p.extra.get("type") or None),
                                         attributes={k: v for k, v in {"options": p.extra.get("options"), "tags": p.extra.get("tag_list"), "categories": p.extra.get("categories")}.items() if v}, source=p.source[:40]))
            with ctx.sm() as s:
                _replace(s, StoreProduct, run_id, rows)
            stats.update(catalog_source=source, products_read=len(rows), products_declared=declared)
            _stage(ctx, run_id, "collections", stats)
            cols, edges, partial = read_collections(c, products, source, pages)
            with ctx.sm() as s:
                counts: dict[str, int] = {}
                for h, _ in edges:
                    counts[h] = counts.get(h, 0) + 1
                _replace(s, StoreCollection, run_id, [StoreCollection(store_id=store_id, run_id=run_id, handle=x["handle"][:300], url=(x["url"] or "")[:600], title=x["title"][:300], declared_count=x["declared"],
                                                                      read_count=counts.get(x["handle"], 0), source=x["source"][:40]) for x in cols])
                _replace(s, StoreEdge, run_id, [StoreEdge(store_id=store_id, run_id=run_id, rel="in_collection", src=h[:300], dst=u[:600]) for h, u in edges])
            stats.update(collections=len(cols), memberships=len(edges), membership_partial=partial)
            _stage(ctx, run_id, "signals", stats)
            col_urls = [x["url"] for x in cols if x["url"]] or [u for u, t in pages if t == "collection"]
            sigs = collect_signals(c, pages, [r.url for r in rows] or [u for u, t in pages if t == "product"], col_urls)
            with ctx.sm() as s:
                _replace(s, PageSignal, run_id, [PageSignal(store_id=store_id, run_id=run_id, url=x["url"][:600], type=x["type"], status=x["status"], title=x["title"], meta=x["meta"], h1=x["h1"], canonical=x["canonical"],
                                                           noindex=x["noindex"], jsonld=x["jsonld"], jsonld_price=x["jsonld_price"], words=x["words"], links=x["links"][:60], found_on=x["found_on"][:600], content_hash=x["content_hash"]) for x in sigs])
            stats["pages_fetched"] = len(sigs)
            stats["collection_features"] = {x["url"]: x["features"] for x in sigs if x.get("features")}
        except BudgetExceeded:
            budget_hit = True
        stats.update(requests=c.requests, skipped_by_robots=c.skipped_by_robots, budget_hit=budget_hit)
        _stage(ctx, run_id, "analysis", stats)
        with ctx.sm() as s:
            s.get(CrawlRun, run_id).stats = dict(stats)          # the rules read the crawl's own stats (sitemap found, robots skips)
            s.commit()
        try:
            from .analysis import analyze_run
            stats["analysis"] = analyze_run(ctx.sm, run_id)
        except Exception:                                   # the crawl's data is still good if scoring fails; say so rather than failing the run
            logging.getLogger("convertiq.crawl").exception("analysis failed for %s", run_id)
            stats["analysis"] = {"error": "Scoring failed; the catalog data was saved."}
        status = "partial" if budget_hit or stats.get("membership_partial") or stats.get("catalog_source", "").endswith("(sample)") else "done"
        if not stats.get("products_read") and not any((stats.get("pages_discovered") or {}).values()):
            status = "blocked"
            stats["note"] = "Nothing public could be read: no sitemap, no product list. The store may block automated visitors or draw products only with JavaScript."
        _finish(ctx, run_id, status, stats, None)
        _trim_old_runs(ctx, store_id)
    except Blocked as e:
        _finish(ctx, run_id, "blocked", stats, str(e))
    except Exception as e:
        if ctx.attempt >= ctx.max_attempts:
            _finish(ctx, run_id, "failed", stats, f"The crawl failed after {ctx.attempt} attempts: {type(e).__name__}.")
        raise                                       # the queue retries it with backoff


def _stage(ctx, run_id: str, stage: str, stats: dict[str, Any] | None = None) -> None:
    with ctx.sm() as s:
        run = s.get(CrawlRun, run_id)
        run.stage = stage
        if stats is not None:
            run.stats = dict(stats)             # progress so far, so the screen can show live counts
        s.commit()


def _finish(ctx, run_id: str, status: str, stats: dict[str, Any], error: str | None) -> None:
    with ctx.sm() as s:
        run = s.get(CrawlRun, run_id)
        if run:
            run.status, run.stage, run.stats, run.error, run.finished = status, "", stats, error, now()
            s.commit()


def _trim_old_runs(ctx, store_id: str) -> None:
    """Keep the last few runs. Their rows go with them (cascade), so storage does not grow without bound."""
    with ctx.sm() as s:
        old = s.scalars(select(CrawlRun).where(CrawlRun.store_id == store_id).order_by(CrawlRun.created.desc()).offset(KEEP_RUNS)).all()
        for r in old:
            for model in (StoreEdge, StoreCollection, StoreProduct, StorePage):
                s.execute(delete(model).where(model.run_id == r.id))
            s.delete(r)
        s.commit()

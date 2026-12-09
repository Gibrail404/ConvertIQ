"""HTTP fetching that is safe to point at a URL a stranger typed in.

Guards against server-side request forgery: only http/https, the host must resolve to public addresses only,
redirects are followed by hand and re-checked, and the body size and time are capped.
Known limit: DNS can change between our check and the connection (rebinding). The deployment runs with no
internal services reachable, and the check is repeated on every redirect.
"""
from __future__ import annotations

import ipaddress
import socket
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import httpx

from .config import get_settings

UA = "ConvertIQ-Auditor/0.2 (+read-only store audit; one polite request at a time)"
MAX_BYTES = 3_000_000
TIMEOUT = 12.0
MAX_REDIRECTS = 5


class FetchError(Exception):
    pass


@dataclass
class Page:
    url: str
    status: int
    text: str
    headers: dict[str, str]
    ms: int
    truncated: bool = False


def check_url(url: str) -> str:
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        raise FetchError("Only http and https URLs are allowed.")
    if not p.hostname:
        raise FetchError("That URL has no host name.")
    if p.username or p.password:
        raise FetchError("URLs with a user name or password are not allowed.")
    if p.port not in (None, 80, 443, 8080, 8443) and not get_settings().allow_private_fetch:
        raise FetchError("Only standard web ports are allowed.")
    if get_settings().allow_private_fetch:
        return url
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise FetchError("That host name does not resolve.") from None
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise FetchError("That address is not a public website.")
    return url


def fetch(url: str, *, accept: str = "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.5", client: httpx.Client | None = None) -> Page:
    own = client is None
    c = client or httpx.Client(timeout=TIMEOUT, headers={"User-Agent": UA, "Accept": accept, "Accept-Language": "en"})
    try:
        cur = url
        for _ in range(MAX_REDIRECTS + 1):
            check_url(cur)
            t0 = time.perf_counter()
            try:
                with c.stream("GET", cur, follow_redirects=False) as r:
                    if r.is_redirect and r.headers.get("location"):
                        cur = urljoin(cur, r.headers["location"])
                        continue
                    chunks, size, trunc = [], 0, False
                    for chunk in r.iter_bytes():
                        size += len(chunk)
                        if size > MAX_BYTES:
                            trunc = True
                            break
                        chunks.append(chunk)
                    body = b"".join(chunks)
                    enc = r.encoding or "utf-8"
                    return Page(cur, r.status_code, body.decode(enc, errors="replace"), {k.lower(): v for k, v in r.headers.items()}, int((time.perf_counter() - t0) * 1000), trunc)
            except httpx.TimeoutException:
                raise FetchError("The site took too long to answer.") from None
            except httpx.HTTPError as e:
                raise FetchError(f"Could not connect: {type(e).__name__}.") from None
        raise FetchError("Too many redirects.")
    finally:
        if own:
            c.close()


def normalise_store_url(raw: str) -> str:
    raw = raw.strip()
    if not raw:
        raise FetchError("Enter a store URL.")
    if "://" not in raw:
        raw = "https://" + raw
    p = urlparse(raw)
    if not p.hostname or "." not in p.hostname and p.hostname != "localhost":
        raise FetchError("That does not look like a web address.")
    return f"{p.scheme}://{p.netloc}{p.path.rstrip('/') if p.path not in ('', '/') else ''}"

"""Async URL unshortener for t.co, lnkd.in, bit.ly, and other redirectors."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urljoin, urlparse

import httpx

from .config import TracerConfig
from .models import Mention
from .normalize import extract_urls_from_text
from .storage import ExposureStore

SHORTENER_DOMAINS = {
    "t.co",
    "lnkd.in",
    "bit.ly",
    "bitly.com",
    "tinyurl.com",
    "ow.ly",
    "buff.ly",
    "rb.gy",
    "is.gd",
    "v.gd",
    "goo.gl",
    "shorturl.at",
    "dlvr.it",
    "ift.tt",
    "tiny.cc",
    "cutt.ly",
    "rebrand.ly",
    "s.id",
    "trib.al",
    "shor.by",
    "youtu.be",
    "redd.it",
    "git.io",
}


def is_shortened_url(url: str) -> bool:
    """Return True if URL belongs to a known URL shortener."""
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return False
    if host.startswith("www."):
        host = host[4:]
    return host in SHORTENER_DOMAINS


def _is_safe_public_host(url: str) -> bool:
    """Block loopback/private/link-local hosts to avoid SSRF when following redirects."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    if not host or host in ("localhost", "localhost.localdomain"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_global
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
        for info in infos:
            addr = info[4][0]
            ip = ipaddress.ip_address(addr)
            if not ip.is_global:
                return False
    except OSError:
        # DNS resolution failure or offline sandbox: let httpx handle or fail cleanly
        return True
    return True


async def resolve_short_url(
    url: str,
    client: httpx.AsyncClient,
    config: TracerConfig,
    store: ExposureStore | None = None,
) -> str:
    """Follow redirects safely up to max_unshorten_hops and return the final destination URL."""
    if store:
        cached = store.get_cached_unshortened(url)
        if cached:
            return cached

    current = url
    headers = {"User-Agent": config.user_agent}

    for _ in range(max(1, config.max_unshorten_hops)):
        if not _is_safe_public_host(current):
            break
        try:
            resp = await client.head(
                current,
                headers=headers,
                follow_redirects=False,
                timeout=min(config.request_timeout, 8.0),
            )
            if resp.status_code in (405, 403):
                resp = await client.get(
                    current,
                    headers=headers,
                    follow_redirects=False,
                    timeout=min(config.request_timeout, 8.0),
                )
        except httpx.HTTPError:
            break

        location = resp.headers.get("location")
        if resp.status_code in (301, 302, 303, 307, 308) and location:
            next_url = urljoin(current, location.strip())
            if next_url == current:
                break
            current = next_url
        else:
            break

    if store and current:
        store.set_cached_unshortened(url, current)
    return current


async def unshorten_mention_links(
    mentions: list[Mention],
    client: httpx.AsyncClient,
    config: TracerConfig,
    store: ExposureStore | None = None,
) -> None:
    """Scan all mentions for shortened URLs and attach resolved destinations in-place."""
    if not config.unshorten_urls:
        return

    short_urls: set[str] = set()
    for m in mentions:
        text_urls = extract_urls_from_text(f"{m.title} {m.snippet}")
        for u in text_urls:
            if u not in m.outbound_links:
                m.outbound_links.append(u)
        for u in m.outbound_links:
            if is_shortened_url(u):
                short_urls.add(u)

    if not short_urls:
        return

    sem = asyncio.Semaphore(max(1, config.max_concurrency))
    resolved_map: dict[str, str] = {}

    async def _worker(short_u: str) -> None:
        async with sem:
            dest = await resolve_short_url(short_u, client, config, store)
            if dest and dest != short_u:
                resolved_map[short_u] = dest

    await asyncio.gather(*(_worker(u) for u in list(short_urls)[:80]))

    for m in mentions:
        for u in m.outbound_links:
            dest = resolved_map.get(u)
            if dest and dest not in m.resolved_links:
                m.resolved_links.append(dest)

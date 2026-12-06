"""Search-engine dork collector for X/Twitter, LinkedIn, YouTube, Medium, Substack, and Web.

Supports free DuckDuckGo HTML search out of the box plus optional API backends
(Brave Search, Tavily, Serper, Exa) when keys are provided in .env or config.json.
"""

from __future__ import annotations

import asyncio
import random
import re
from html import unescape
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from ..models import Mention, RepoTarget
from ..normalize import detect_platform, extract_author_from_url, extract_urls_from_text, normalize_url
from .base import BaseCollector, CollectorContext, CollectorResult


class _DDGHtmlParser(HTMLParser):
    """Minimal stdlib parser for DuckDuckGo HTML search result blocks."""

    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict[str, str]] = []
        self._in_title_link = False
        self._in_snippet = False
        self._current: dict[str, str] | None = None
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k: (v or "") for k, v in attrs}
        cls = attr_map.get("class", "")
        if tag == "a" and "result__a" in cls:
            self._in_title_link = True
            self._buf = []
            href = _unwrap_ddg_redirect(attr_map.get("href", ""))
            self._current = {"url": href, "title": "", "snippet": ""}
        elif tag in ("a", "div", "span") and "result__snippet" in cls and self._current is not None:
            self._in_snippet = True
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_title_link and self._current is not None:
            self._current["title"] = re.sub(r"\s+", " ", unescape("".join(self._buf))).strip()
            self._in_title_link = False
            self._buf = []
        elif self._in_snippet and self._current is not None:
            self._current["snippet"] = re.sub(r"\s+", " ", unescape("".join(self._buf))).strip()
            self._in_snippet = False
            self._buf = []
            if self._current.get("url"):
                self.results.append(self._current)
            self._current = None

    def handle_data(self, data: str) -> None:
        if self._in_title_link or self._in_snippet:
            self._buf.append(data)


def _unwrap_ddg_redirect(href: str) -> str:
    if not href:
        return ""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if "duckduckgo.com" in (parsed.hostname or "") and parsed.path.startswith("/l/"):
        qs = parse_qs(parsed.query)
        uddg = qs.get("uddg")
        if uddg:
            return unquote(uddg[0])
    return href


def build_dork_queries(target: RepoTarget) -> list[tuple[str, str]]:
    """Return clean, high-precision keyword queries for Google/Brave/Tavily/DDG."""
    full = target.full_name
    url_q = f"github.com/{full}"
    queries: list[tuple[str, str]] = [
        ("keyword_pair", f"{target.repo} {target.owner}"),
        ("web_url", f'"{url_q}"'),
        ("web_full", f'"{full}"'),
        ("x", f'site:x.com "{full}"'),
        ("linkedin", f'site:linkedin.com "{full}"'),
        ("telegram", f'site:t.me "{full}"'),
        ("youtube", f'site:youtube.com "{full}"'),
    ]
    for idx, kw in enumerate(target.custom_keywords[:3]):
        cleaned = kw.strip()
        if cleaned:
            queries.append((f"kw{idx + 1}", f'"{cleaned}"'))
    return queries


class SearchDorksCollector(BaseCollector):
    name = "dorks"
    label = "Web & Social Dorks"
    description = "Search dorks for X/Twitter, LinkedIn, YouTube, Medium, Substack & open web (DDG + optional Brave/Tavily/Serper/Exa)"
    default_interval_seconds = 3600

    async def collect(self, target: RepoTarget, ctx: CollectorContext) -> CollectorResult:
        mentions: list[Mention] = []
        seen: set[str] = set()
        rate_limited = False

        dorks = build_dork_queries(target)
        used_api_backend = False

        if ctx.config.brave_api_key:
            used_api_backend = True
            rl = await self._run_brave(dorks, ctx, mentions, seen)
            rate_limited = rate_limited or rl

        if ctx.config.tavily_api_key:
            used_api_backend = True
            rl = await self._run_tavily(dorks, ctx, mentions, seen)
            rate_limited = rate_limited or rl

        if ctx.config.serper_api_key:
            used_api_backend = True
            rl = await self._run_serper(dorks, ctx, mentions, seen)
            rate_limited = rate_limited or rl

        if ctx.config.exa_api_key:
            used_api_backend = True
            rl = await self._run_exa(target, ctx, mentions, seen)
            rate_limited = rate_limited or rl

        # Always allow DuckDuckGo as zero-key default (or supplement if no paid keys)
        if not used_api_backend:
            rl = await self._run_duckduckgo(dorks, ctx, mentions, seen)
            rate_limited = rate_limited or rl

        return CollectorResult(mentions=mentions, rate_limited=rate_limited)

    def _add_result(
        self,
        url: str,
        title: str,
        snippet: str,
        query: str,
        backend: str,
        published_at: str | None,
        mentions: list[Mention],
        seen: set[str],
    ) -> None:
        if not url or not url.startswith(("http://", "https://")):
            return
        canon = normalize_url(url)
        if not canon or canon in seen:
            return
        seen.add(canon)
        platform = detect_platform(canon, fallback="web")
        author = extract_author_from_url(url, platform)
        outbound = extract_urls_from_text(f"{title} {snippet}")

        mentions.append(
            Mention(
                url=url,
                canonical_url=canon,
                platform=platform,
                source_collector=f"{self.name}:{backend}",
                title=title or url,
                snippet=snippet[:400],
                author=author,
                published_at=published_at,
                outbound_links=outbound,
                matched_query=query,
            )
        )

    async def _run_duckduckgo(
        self,
        dorks: list[tuple[str, str]],
        ctx: CollectorContext,
        mentions: list[Mention],
        seen: set[str],
    ) -> bool:
        rate_limited = False
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        }
        for idx, (_label, query) in enumerate(dorks):
            if idx > 0:
                await asyncio.sleep(random.uniform(0.4, 0.9))
            try:
                resp = await ctx.client.post(
                    "https://html.duckduckgo.com/html/",
                    data={"q": query, "kl": "wt-wt"},
                    headers=headers,
                    timeout=ctx.config.request_timeout,
                )
            except httpx.HTTPError:
                continue

            if resp.status_code in (403, 429):
                rate_limited = True
                break
            if resp.status_code != 200:
                continue

            parser = _DDGHtmlParser()
            parser.feed(resp.text)
            for row in parser.results[:15]:
                self._add_result(
                    url=row.get("url", ""),
                    title=row.get("title", ""),
                    snippet=row.get("snippet", ""),
                    query=query,
                    backend="ddg",
                    published_at=None,
                    mentions=mentions,
                    seen=seen,
                )
        return rate_limited

    async def _run_brave(
        self,
        dorks: list[tuple[str, str]],
        ctx: CollectorContext,
        mentions: list[Mention],
        seen: set[str],
    ) -> bool:
        rate_limited = False
        headers = {
            "Accept": "application/json",
            "X-Subscription-Token": ctx.config.brave_api_key,
            "User-Agent": ctx.config.user_agent,
        }
        for _label, query in dorks:
            try:
                resp = await ctx.client.get(
                    "https://api.search.brave.com/res/v1/web/search",
                    params={"q": query, "count": 15},
                    headers=headers,
                    timeout=ctx.config.request_timeout,
                )
            except httpx.HTTPError:
                continue

            if resp.status_code == 429:
                rate_limited = True
                break
            if resp.status_code != 200:
                continue
            try:
                payload = resp.json()
            except ValueError:
                continue

            for item in ((payload.get("web") or {}).get("results") or []):
                if not isinstance(item, dict):
                    continue
                self._add_result(
                    url=str(item.get("url") or ""),
                    title=str(item.get("title") or ""),
                    snippet=str(item.get("description") or ""),
                    query=query,
                    backend="brave",
                    published_at=str(item.get("page_age") or "") or None,
                    mentions=mentions,
                    seen=seen,
                )
        return rate_limited

    async def _run_tavily(
        self,
        dorks: list[tuple[str, str]],
        ctx: CollectorContext,
        mentions: list[Mention],
        seen: set[str],
    ) -> bool:
        rate_limited = False
        for _label, query in dorks:
            try:
                resp = await ctx.client.post(
                    "https://api.tavily.com/search",
                    json={
                        "api_key": ctx.config.tavily_api_key,
                        "query": query,
                        "max_results": 10,
                        "search_depth": "basic",
                    },
                    timeout=ctx.config.request_timeout,
                )
            except httpx.HTTPError:
                continue

            if resp.status_code == 429:
                rate_limited = True
                break
            if resp.status_code != 200:
                continue
            try:
                payload = resp.json()
            except ValueError:
                continue

            for item in payload.get("results", []):
                if not isinstance(item, dict):
                    continue
                self._add_result(
                    url=str(item.get("url") or ""),
                    title=str(item.get("title") or ""),
                    snippet=str(item.get("content") or ""),
                    query=query,
                    backend="tavily",
                    published_at=str(item.get("published_date") or "") or None,
                    mentions=mentions,
                    seen=seen,
                )
        return rate_limited

    async def _run_serper(
        self,
        dorks: list[tuple[str, str]],
        ctx: CollectorContext,
        mentions: list[Mention],
        seen: set[str],
    ) -> bool:
        rate_limited = False
        headers = {
            "X-API-KEY": ctx.config.serper_api_key,
            "Content-Type": "application/json",
        }
        for _label, query in dorks:
            try:
                resp = await ctx.client.post(
                    "https://google.serper.dev/search",
                    json={"q": query, "num": 15},
                    headers=headers,
                    timeout=ctx.config.request_timeout,
                )
            except httpx.HTTPError:
                continue
            if resp.status_code == 429:
                rate_limited = True
                break
            if resp.status_code != 200:
                continue
            try:
                payload = resp.json()
            except ValueError:
                continue
            for item in payload.get("organic", []):
                if not isinstance(item, dict):
                    continue
                self._add_result(
                    url=str(item.get("link") or ""),
                    title=str(item.get("title") or ""),
                    snippet=str(item.get("snippet") or ""),
                    query=query,
                    backend="serper",
                    published_at=None,
                    mentions=mentions,
                    seen=seen,
                )
        return rate_limited

    async def _run_exa(
        self,
        target: RepoTarget,
        ctx: CollectorContext,
        mentions: list[Mention],
        seen: set[str],
    ) -> bool:
        headers = {
            "x-api-key": ctx.config.exa_api_key,
            "Content-Type": "application/json",
        }
        query = f"github.com/{target.full_name}"
        try:
            resp = await ctx.client.post(
                "https://api.exa.ai/search",
                json={"query": query, "numResults": 20, "type": "keyword"},
                headers=headers,
                timeout=ctx.config.request_timeout,
            )
        except httpx.HTTPError:
            return False
        if resp.status_code == 429:
            return True
        if resp.status_code != 200:
            return False
        try:
            payload = resp.json()
        except ValueError:
            return False
        for item in payload.get("results", []):
            if not isinstance(item, dict):
                continue
            self._add_result(
                url=str(item.get("url") or ""),
                title=str(item.get("title") or ""),
                snippet=str(item.get("text") or "")[:400],
                query=query,
                backend="exa",
                published_at=str(item.get("publishedDate") or "") or None,
                mentions=mentions,
                seen=seen,
            )
        return False

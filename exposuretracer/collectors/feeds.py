"""RSS/Atom tech digests + optional YouTube Data API collector."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import timezone
from email.utils import parsedate_to_datetime

import httpx

from ..models import Mention, RepoTarget
from ..normalize import detect_platform, extract_urls_from_text, normalize_url
from .base import BaseCollector, CollectorContext, CollectorResult

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")


def _parse_rss_date(raw: str | None) -> str | None:
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None
    # Try ISO-8601 first
    if _ISO_DATE_RE.match(text):
        return text
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    except (TypeError, ValueError):
        return None


def _local_name(tag: str) -> str:
    return tag.split("}", 1)[-1].lower() if "}" in tag else tag.lower()


def parse_feed_xml(xml_text: str) -> list[dict[str, str]]:
    """Parse RSS 2.0 or Atom XML into normalized item dicts."""
    items: list[dict[str, str]] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return items

    for elem in root.iter():
        lname = _local_name(elem.tag)
        if lname not in ("item", "entry"):
            continue
        title = ""
        link = ""
        summary = ""
        author = ""
        pub = ""
        for child in elem:
            cname = _local_name(child.tag)
            text = (child.text or "").strip()
            if cname == "title" and text:
                title = text
            elif cname == "link":
                href = child.attrib.get("href") or text
                if href and not link:
                    link = href.strip()
            elif cname in ("description", "summary", "content") and text and not summary:
                summary = text
            elif cname in ("pubdate", "published", "updated") and text and not pub:
                pub = text
            elif cname in ("author", "creator"):
                if text:
                    author = text
                else:
                    for sub in child:
                        if _local_name(sub.tag) == "name" and (sub.text or "").strip():
                            author = (sub.text or "").strip()
        if link:
            items.append(
                {
                    "title": title,
                    "link": link,
                    "summary": summary,
                    "author": author,
                    "published_at": _parse_rss_date(pub) or "",
                }
            )
    return items


class FeedsAndYouTubeCollector(BaseCollector):
    name = "feeds"
    label = "RSS Digests & YouTube"
    description = "Scans configured RSS/Atom tech feeds (with ETag caching) + optional YouTube API"
    default_interval_seconds = 1800

    async def collect(self, target: RepoTarget, ctx: CollectorContext) -> CollectorResult:
        mentions: list[Mention] = []
        seen: set[str] = set()
        rate_limited = False

        needles = [
            f"github.com/{target.full_name}".lower(),
            target.full_name.lower(),
            f"{target.owner} {target.repo}".lower(),
        ]
        for kw in target.custom_keywords:
            if kw.strip():
                needles.append(kw.strip().lower())

        # 1. RSS / Atom feeds with conditional ETag / Last-Modified headers
        for feed_url in ctx.config.rss_feeds:
            headers = {"User-Agent": ctx.config.user_agent}
            cache_key = f"rss:{feed_url}"
            if ctx.store:
                etag, last_mod = ctx.store.get_http_validators(cache_key)
                if etag:
                    headers["If-None-Match"] = etag
                if last_mod:
                    headers["If-Modified-Since"] = last_mod

            try:
                resp = await ctx.client.get(
                    feed_url,
                    headers=headers,
                    timeout=min(ctx.config.request_timeout, 10.0),
                )
            except httpx.HTTPError:
                continue

            if resp.status_code == 304:
                continue
            if resp.status_code == 429:
                rate_limited = True
                continue
            if resp.status_code != 200:
                continue

            if ctx.store:
                ctx.store.set_http_validators(
                    cache_key,
                    resp.headers.get("ETag"),
                    resp.headers.get("Last-Modified"),
                )

            for item in parse_feed_xml(resp.text):
                haystack = f"{item['title']} {item['summary']} {item['link']}".lower()
                matched = next((n for n in needles if n in haystack), None)
                if not matched:
                    continue
                canon = normalize_url(item["link"])
                if not canon or canon in seen:
                    continue
                seen.add(canon)
                mentions.append(
                    Mention(
                        url=item["link"],
                        canonical_url=canon,
                        platform=detect_platform(canon, fallback="rss"),
                        source_collector=self.name,
                        title=item["title"] or canon,
                        snippet=item["summary"][:400],
                        author=item["author"],
                        published_at=item["published_at"] or None,
                        outbound_links=extract_urls_from_text(item["summary"]),
                        matched_query=matched,
                    )
                )

        # 2. Optional YouTube Data API v3 search
        if ctx.config.youtube_api_key:
            rl = await self._collect_youtube_api(target, ctx, mentions, seen)
            rate_limited = rate_limited or rl

        return CollectorResult(mentions=mentions, rate_limited=rate_limited)

    async def _collect_youtube_api(
        self,
        target: RepoTarget,
        ctx: CollectorContext,
        mentions: list[Mention],
        seen: set[str],
    ) -> bool:
        query = f'"{target.full_name}" OR "github.com/{target.full_name}"'
        try:
            resp = await ctx.client.get(
                "https://www.googleapis.com/youtube/v3/search",
                params={
                    "part": "snippet",
                    "type": "video",
                    "order": "date",
                    "maxResults": 15,
                    "q": query,
                    "key": ctx.config.youtube_api_key,
                },
                timeout=ctx.config.request_timeout,
            )
        except httpx.HTTPError:
            return False

        if resp.status_code in (403, 429):
            return True
        if resp.status_code != 200:
            return False
        try:
            payload = resp.json()
        except ValueError:
            return False

        for item in payload.get("items", []):
            if not isinstance(item, dict):
                continue
            vid = str((item.get("id") or {}).get("videoId") or "")
            if not vid:
                continue
            url = f"https://youtube.com/watch?v={vid}"
            canon = normalize_url(url)
            if canon in seen:
                continue
            seen.add(canon)
            sn = item.get("snippet") or {}
            mentions.append(
                Mention(
                    url=url,
                    canonical_url=canon,
                    platform="youtube",
                    source_collector=f"{self.name}:youtube",
                    title=str(sn.get("title") or f"YouTube video {vid}"),
                    snippet=str(sn.get("description") or "")[:400],
                    author=str(sn.get("channelTitle") or ""),
                    published_at=str(sn.get("publishedAt") or "") or None,
                    outbound_links=extract_urls_from_text(str(sn.get("description") or "")),
                    matched_query=query,
                )
            )
        return False

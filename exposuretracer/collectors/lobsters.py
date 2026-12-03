"""Lobste.rs collector via public search page parser."""

from __future__ import annotations

from html import unescape
import re

import httpx

from ..models import Mention, RepoTarget
from ..normalize import normalize_url
from .base import BaseCollector, CollectorContext, CollectorResult

_STORY_BLOCK_RE = re.compile(
    r'<li[^>]*id="story_([^"]+)"[^>]*>(.*?)</li>',
    re.DOTALL | re.IGNORECASE,
)
_LINK_RE = re.compile(
    r'class="u-url"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
    re.DOTALL | re.IGNORECASE,
)
_COMMENTS_RE = re.compile(r'href="(/s/[^"]+)"', re.IGNORECASE)
_SCORE_RE = re.compile(r'class="score"[^>]*>(\d+)<', re.IGNORECASE)
_AUTHOR_RE = re.compile(r'class="u-author[^"]*"[^>]*>([^<]+)<', re.IGNORECASE)
_TIME_RE = re.compile(r'<time[^>]*datetime="([^"]+)"', re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")


class LobstersCollector(BaseCollector):
    name = "lobsters"
    label = "Lobste.rs"
    description = "Lobste.rs stories & discussions"
    default_interval_seconds = 1800

    async def collect(self, target: RepoTarget, ctx: CollectorContext) -> CollectorResult:
        mentions: list[Mention] = []
        seen: set[str] = set()
        rate_limited = False

        for query in target.queries[:2]:
            try:
                resp = await ctx.client.get(
                    "https://lobste.rs/search",
                    params={"q": query, "what": "stories", "order": "newest"},
                    headers={"User-Agent": ctx.config.user_agent},
                    timeout=ctx.config.request_timeout,
                )
            except httpx.HTTPError:
                continue

            if resp.status_code == 429:
                rate_limited = True
                break
            if resp.status_code != 200:
                continue

            html_text = resp.text
            for short_id, block in _STORY_BLOCK_RE.findall(html_text):
                comments_m = _COMMENTS_RE.search(block)
                story_url = (
                    f"https://lobste.rs{comments_m.group(1)}"
                    if comments_m
                    else f"https://lobste.rs/s/{short_id}"
                )
                canon = normalize_url(story_url)
                if canon in seen:
                    continue
                seen.add(canon)

                link_m = _LINK_RE.search(block)
                outbound: list[str] = []
                title = f"Lobste.rs story {short_id}"
                if link_m:
                    ext_href = unescape(link_m.group(1)).strip()
                    if ext_href.startswith("http"):
                        outbound.append(ext_href)
                    title = unescape(_TAG_RE.sub("", link_m.group(2))).strip() or title

                score_m = _SCORE_RE.search(block)
                author_m = _AUTHOR_RE.search(block)
                time_m = _TIME_RE.search(block)

                mentions.append(
                    Mention(
                        url=story_url,
                        canonical_url=canon,
                        platform="lobsters",
                        source_collector=self.name,
                        title=title,
                        snippet=title,
                        author=unescape(author_m.group(1)).strip() if author_m else "",
                        published_at=time_m.group(1).strip() if time_m else None,
                        likes=int(score_m.group(1)) if score_m else 0,
                        outbound_links=outbound,
                        matched_query=query,
                    )
                )

        return CollectorResult(mentions=mentions, rate_limited=rate_limited)

"""Hacker News collector via Algolia HN Search API (real-time, no auth required)."""

from __future__ import annotations

from datetime import datetime, timezone
from html import unescape
import re

import httpx

from ..models import Mention, RepoTarget
from ..normalize import extract_urls_from_text, normalize_url
from .base import BaseCollector, CollectorContext, CollectorResult

_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str) -> str:
    return re.sub(r"\s+", " ", unescape(_TAG_RE.sub(" ", text or ""))).strip()


class HackerNewsCollector(BaseCollector):
    name = "hackernews"
    label = "Hacker News"
    description = "Real-time HN stories & comments via Algolia HN API"
    default_interval_seconds = 900

    async def collect(self, target: RepoTarget, ctx: CollectorContext) -> CollectorResult:
        mentions: list[Mention] = []
        seen_ids: set[str] = set()
        rate_limited = False

        queries = target.queries[:3]
        for query in queries:
            url = "https://hn.algolia.com/api/v1/search_by_date"
            params = {
                "query": query,
                "hitsPerPage": min(ctx.config.max_results_per_source, 50),
                "tags": "(story,comment)",
            }
            try:
                resp = await ctx.client.get(
                    url,
                    params=params,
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

            try:
                payload = resp.json()
            except ValueError:
                continue

            for hit in payload.get("hits", []):
                if not isinstance(hit, dict):
                    continue
                oid = str(hit.get("objectID") or "")
                if not oid or oid in seen_ids:
                    continue
                seen_ids.add(oid)

                hn_url = f"https://news.ycombinator.com/item?id={oid}"
                is_comment = "comment" in (hit.get("_tags") or [])
                title = str(hit.get("title") or hit.get("story_title") or "").strip()
                raw_text = str(hit.get("comment_text") or hit.get("story_text") or "")
                snippet = _strip_html(raw_text)[:400]
                if is_comment and title:
                    title = f"[Comment] {title}"

                outbound: list[str] = []
                story_url = str(hit.get("url") or hit.get("story_url") or "").strip()
                if story_url:
                    outbound.append(story_url)
                for extracted in extract_urls_from_text(_strip_html(raw_text)):
                    if extracted not in outbound:
                        outbound.append(extracted)

                parent_story = hit.get("story_id")
                if is_comment and parent_story:
                    parent_url = f"https://news.ycombinator.com/item?id={parent_story}"
                    if parent_url not in outbound:
                        outbound.append(parent_url)

                published_at = None
                ts = hit.get("created_at_i")
                if isinstance(ts, (int, float)):
                    published_at = (
                        datetime.fromtimestamp(ts, tz=timezone.utc)
                        .replace(microsecond=0)
                        .isoformat()
                        .replace("+00:00", "Z")
                    )
                elif hit.get("created_at"):
                    published_at = str(hit["created_at"])

                mentions.append(
                    Mention(
                        url=hn_url,
                        canonical_url=normalize_url(hn_url),
                        platform="hackernews",
                        source_collector=self.name,
                        title=title or f"HN item #{oid}",
                        snippet=snippet,
                        author=str(hit.get("author") or ""),
                        published_at=published_at,
                        likes=int(hit.get("points") or 0),
                        comments=int(hit.get("num_comments") or 0),
                        outbound_links=outbound,
                        matched_query=query,
                    )
                )

        return CollectorResult(mentions=mentions, rate_limited=rate_limited)

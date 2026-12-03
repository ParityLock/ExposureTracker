"""Dev.to collector via public Forem search feed endpoint."""

from __future__ import annotations

from datetime import datetime, timezone

import httpx

from ..models import Mention, RepoTarget
from ..normalize import normalize_url
from .base import BaseCollector, CollectorContext, CollectorResult


class DevToCollector(BaseCollector):
    name = "devto"
    label = "Dev.to"
    description = "Dev.to articles mentioning the repository"
    default_interval_seconds = 1800

    async def collect(self, target: RepoTarget, ctx: CollectorContext) -> CollectorResult:
        mentions: list[Mention] = []
        seen: set[str] = set()
        rate_limited = False

        for query in target.queries[:2]:
            try:
                resp = await ctx.client.get(
                    "https://dev.to/search/feed_content",
                    params={
                        "per_page": min(ctx.config.max_results_per_source, 25),
                        "page": 0,
                        "search_fields": query,
                        "class_name": "Article",
                    },
                    headers={
                        "User-Agent": ctx.config.user_agent,
                        "Accept": "application/json",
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
                data = resp.json()
            except ValueError:
                continue

            for item in data.get("result", []):
                if not isinstance(item, dict):
                    continue
                path = str(item.get("path") or "").strip()
                if not path:
                    continue
                url = path if path.startswith("http") else f"https://dev.to{path}"
                canon = normalize_url(url)
                if canon in seen:
                    continue
                seen.add(canon)

                user = item.get("user") or {}
                author = str(user.get("username") or user.get("name") or "")
                ts = item.get("published_at_int")
                published_at = None
                if isinstance(ts, (int, float)) and ts > 0:
                    published_at = (
                        datetime.fromtimestamp(ts, tz=timezone.utc)
                        .replace(microsecond=0)
                        .isoformat()
                        .replace("+00:00", "Z")
                    )

                title = str(item.get("title") or "").strip()
                snippet = str(item.get("highlight", {}).get("body_text") or item.get("description") or "")
                mentions.append(
                    Mention(
                        url=url,
                        canonical_url=canon,
                        platform="devto",
                        source_collector=self.name,
                        title=title or "Dev.to article",
                        snippet=snippet[:400],
                        author=f"@{author}" if author and not author.startswith("@") else author,
                        published_at=published_at,
                        likes=int(item.get("public_reactions_count") or 0),
                        comments=int(item.get("comments_count") or 0),
                        matched_query=query,
                    )
                )

        return CollectorResult(mentions=mentions, rate_limited=rate_limited)

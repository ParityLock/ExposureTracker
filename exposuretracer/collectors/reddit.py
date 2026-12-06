"""Reddit collector using public JSON search endpoints + Pullpush archive fallback."""

from __future__ import annotations

from datetime import datetime, timezone

import httpx

from ..models import Mention, RepoTarget
from ..normalize import extract_urls_from_text, normalize_url
from .base import BaseCollector, CollectorContext, CollectorResult


def _epoch_to_iso(ts: object) -> str | None:
    if isinstance(ts, (int, float)) and ts > 0:
        return (
            datetime.fromtimestamp(ts, tz=timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z")
        )
    return None


class RedditCollector(BaseCollector):
    name = "reddit"
    label = "Reddit"
    description = "Reddit submissions via JSON search + Pullpush archive fallback"
    default_interval_seconds = 2700

    async def collect(self, target: RepoTarget, ctx: CollectorContext) -> CollectorResult:
        mentions: list[Mention] = []
        seen_urls: set[str] = set()
        rate_limited = False
        retry_after: int | None = None

        headers = {
            "User-Agent": f"{ctx.config.user_agent} (Reddit public JSON reader)",
            "Accept": "application/json",
        }

        reddit_queries = [
            f'url:"github.com/{target.owner}/{target.repo}"',
            f'"{target.owner}/{target.repo}"',
        ]
        if len(target.queries) >= 3:
            reddit_queries.append(f'"{target.queries[2]}"')

        # 1. Reddit native public JSON search
        for query in reddit_queries:
            try:
                resp = await ctx.client.get(
                    "https://www.reddit.com/search.json",
                    params={
                        "q": query,
                        "sort": "new",
                        "limit": min(ctx.config.max_results_per_source, 50),
                        "t": "all",
                    },
                    headers=headers,
                    timeout=ctx.config.request_timeout,
                )
            except httpx.HTTPError:
                continue

            if resp.status_code == 429:
                rate_limited = True
                ra = resp.headers.get("Retry-After")
                if ra and ra.isdigit():
                    retry_after = int(ra)
                break
            if resp.status_code != 200:
                continue

            try:
                data = resp.json()
            except ValueError:
                continue

            children = ((data.get("data") or {}).get("children") or []) if isinstance(data, dict) else []
            for child in children:
                post = (child or {}).get("data") if isinstance(child, dict) else None
                if not isinstance(post, dict):
                    continue
                permalink = str(post.get("permalink") or "").strip()
                if not permalink:
                    continue
                post_url = f"https://reddit.com{permalink}"
                canon = normalize_url(post_url)
                if canon in seen_urls:
                    continue
                seen_urls.add(canon)

                selftext = str(post.get("selftext") or "").strip()
                outbound: list[str] = []
                ext_url = str(post.get("url") or "").strip()
                if ext_url and "reddit.com" not in ext_url:
                    outbound.append(ext_url)
                for u in extract_urls_from_text(selftext):
                    if u not in outbound:
                        outbound.append(u)

                sub = str(post.get("subreddit") or "")
                author = str(post.get("author") or "")
                title = str(post.get("title") or "").strip()
                if sub:
                    title = f"[r/{sub}] {title}"

                mentions.append(
                    Mention(
                        url=post_url,
                        canonical_url=canon,
                        platform="reddit",
                        source_collector=self.name,
                        title=title,
                        snippet=selftext[:400],
                        author=f"u/{author}" if author and not author.startswith("u/") else author,
                        published_at=_epoch_to_iso(post.get("created_utc")),
                        likes=int(post.get("ups") or post.get("score") or 0),
                        comments=int(post.get("num_comments") or 0),
                        reposts=int(post.get("num_crossposts") or 0),
                        outbound_links=outbound,
                        matched_query=query,
                    )
                )

        # 2. Pullpush Reddit mirror (catches comments & archived posts even when Reddit throttles)
        await self._collect_pullpush(target, ctx, mentions, seen_urls)

        return CollectorResult(
            mentions=mentions,
            rate_limited=rate_limited,
            retry_after_seconds=retry_after,
        )

    async def _collect_pullpush(
        self,
        target: RepoTarget,
        ctx: CollectorContext,
        mentions: list[Mention],
        seen_urls: set[str],
    ) -> None:
        endpoints = [
            ("https://api.pullpush.io/reddit/search/submission/", False),
            ("https://api.pullpush.io/reddit/search/comment/", True),
        ]
        # Query by repo name on Pullpush (Reddit URLs live in link field; filter.py drops unrelated hits)
        for query in (target.full_name, target.repo):
            for endpoint, is_comment in endpoints:
                try:
                    resp = await ctx.client.get(
                        endpoint,
                        params={"q": query, "size": 25},
                        headers={"User-Agent": ctx.config.user_agent},
                        timeout=min(ctx.config.request_timeout, 10.0),
                    )
                    if resp.status_code != 200:
                        continue
                    payload = resp.json()
                except (httpx.HTTPError, ValueError):
                    continue

                items = payload.get("data", []) if isinstance(payload, dict) else []
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    permalink = str(item.get("permalink") or "").strip()
                    if not permalink:
                        sub = str(item.get("subreddit") or "")
                        link_id = str(item.get("link_id") or "").replace("t3_", "")
                        cid = str(item.get("id") or "")
                        if sub and link_id and cid and is_comment:
                            permalink = f"/r/{sub}/comments/{link_id}/_/{cid}"
                        elif sub and cid and not is_comment:
                            permalink = f"/r/{sub}/comments/{cid}"
                    if not permalink:
                        continue
                    post_url = f"https://reddit.com{permalink}"
                    canon = normalize_url(post_url)
                    if canon in seen_urls:
                        continue
                    seen_urls.add(canon)

                    body = str(item.get("body") or item.get("selftext") or "").strip()
                    sub = str(item.get("subreddit") or "")
                    author = str(item.get("author") or "")
                    raw_title = str(item.get("title") or "").strip()
                    if is_comment:
                        title = f"[r/{sub} comment] {body[:90]}" if sub else f"[Reddit comment] {body[:90]}"
                    else:
                        title = f"[r/{sub}] {raw_title}" if sub else raw_title

                    outbound: list[str] = []
                    ext = str(item.get("url") or "").strip()
                    if ext and "reddit.com" not in ext:
                        outbound.append(ext)
                    for u in extract_urls_from_text(body):
                        if u not in outbound:
                            outbound.append(u)

                    mentions.append(
                        Mention(
                            url=post_url,
                            canonical_url=canon,
                            platform="reddit",
                            source_collector=self.name,
                            title=title,
                            snippet=body[:400],
                            author=f"u/{author}" if author and not author.startswith("u/") else author,
                            published_at=_epoch_to_iso(item.get("created_utc")),
                            likes=int(item.get("score") or 0),
                            comments=int(item.get("num_comments") or 0),
                            outbound_links=outbound,
                            matched_query=query,
                        )
                    )

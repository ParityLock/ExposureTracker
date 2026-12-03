"""Bluesky collector via public ATProto AppView API (real-time, zero auth)."""

from __future__ import annotations

import httpx

from ..models import Mention, RepoTarget
from ..normalize import extract_urls_from_text, normalize_url
from .base import BaseCollector, CollectorContext, CollectorResult


def _at_uri_to_web_url(uri: str, handle: str) -> str:
    # at://did:plc:.../app.bsky.feed.post/<rkey> -> https://bsky.app/profile/<handle>/post/<rkey>
    parts = uri.split("/")
    rkey = parts[-1] if parts else ""
    if handle and rkey:
        return f"https://bsky.app/profile/{handle}/post/{rkey}"
    return uri


class BlueskyCollector(BaseCollector):
    name = "bluesky"
    label = "Bluesky"
    description = "Real-time Bluesky posts via public AppView searchPosts API"
    default_interval_seconds = 900

    async def collect(self, target: RepoTarget, ctx: CollectorContext) -> CollectorResult:
        mentions: list[Mention] = []
        seen_urls: set[str] = set()
        rate_limited = False

        for query in target.queries[:3]:
            try:
                resp = await ctx.client.get(
                    "https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts",
                    params={
                        "q": query,
                        "sort": "latest",
                        "limit": min(ctx.config.max_results_per_source, 40),
                    },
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
                data = resp.json()
            except ValueError:
                continue

            for post in data.get("posts", []):
                if not isinstance(post, dict):
                    continue
                author_obj = post.get("author") or {}
                handle = str(author_obj.get("handle") or "").strip()
                uri = str(post.get("uri") or "").strip()
                web_url = _at_uri_to_web_url(uri, handle)
                canon = normalize_url(web_url)
                if not canon or canon in seen_urls:
                    continue
                seen_urls.add(canon)

                record = post.get("record") or {}
                text = str(record.get("text") or "").strip()
                published_at = str(record.get("createdAt") or post.get("indexedAt") or "").strip() or None

                outbound = extract_urls_from_text(text)

                # Extract external embed links & facet URIs
                embed = post.get("embed") or {}
                if isinstance(embed, dict):
                    ext = embed.get("external") or {}
                    if isinstance(ext, dict) and ext.get("uri"):
                        u = str(ext["uri"])
                        if u not in outbound:
                            outbound.append(u)
                    # Quoted post link
                    rec_embed = embed.get("record") or {}
                    if isinstance(rec_embed, dict) and rec_embed.get("uri"):
                        q_author = ((rec_embed.get("author") or {}).get("handle")) or ""
                        q_url = _at_uri_to_web_url(str(rec_embed["uri"]), str(q_author))
                        if q_url and q_url not in outbound:
                            outbound.append(q_url)

                for facet in record.get("facets") or []:
                    for feat in (facet or {}).get("features") or []:
                        if isinstance(feat, dict) and feat.get("uri"):
                            u = str(feat["uri"])
                            if u not in outbound:
                                outbound.append(u)

                mentions.append(
                    Mention(
                        url=web_url,
                        canonical_url=canon,
                        platform="bluesky",
                        source_collector=self.name,
                        title=(text[:100] + ("..." if len(text) > 100 else "")) or f"Bluesky post by @{handle}",
                        snippet=text[:400],
                        author=f"@{handle}" if handle else "",
                        published_at=published_at,
                        likes=int(post.get("likeCount") or 0),
                        comments=int(post.get("replyCount") or 0),
                        reposts=int(post.get("repostCount") or 0) + int(post.get("quoteCount") or 0),
                        outbound_links=outbound,
                        matched_query=query,
                    )
                )

        return CollectorResult(mentions=mentions, rate_limited=rate_limited)

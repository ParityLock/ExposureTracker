"""Public Telegram channel active search & embed enricher (zero Telegram API keys required)."""

from __future__ import annotations

import re
from html import unescape
from urllib.parse import urlparse

import httpx

from ..models import Mention, RepoTarget
from ..normalize import extract_urls_from_text, normalize_url
from .base import BaseCollector, CollectorContext, CollectorResult

_TG_MSG_BLOCK_RE = re.compile(
    r'<div class="tgme_widget_message_wrap[^"]*">(.*?)</div>\s*</div>\s*</div>',
    re.DOTALL | re.IGNORECASE,
)
_TG_DATA_POST_RE = re.compile(r'data-post="([^"]+)"', re.IGNORECASE)
_TG_MSG_TEXT_RE = re.compile(
    r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>',
    re.DOTALL | re.IGNORECASE,
)
_TG_VIEWS_RE = re.compile(
    r'<span class="tgme_widget_message_views"[^>]*>([^<]+)</span>',
    re.IGNORECASE,
)
_TG_TIME_RE = re.compile(
    r'<time[^>]*datetime="([^"]+)"',
    re.IGNORECASE,
)
_TG_TITLE_RE = re.compile(
    r'<div class="tgme_widget_message_owner_name"[^>]*>(.*?)</div>',
    re.DOTALL | re.IGNORECASE,
)
_TAG_RE = re.compile(r"<[^>]+>")


def parse_compact_count(raw: str) -> int:
    """Parse Telegram view strings like '1.4K' or '2.1M' into integers."""
    text = (raw or "").strip().upper().replace(",", "")
    if not text:
        return 0
    mult = 1
    if text.endswith("K"):
        mult = 1_000
        text = text[:-1]
    elif text.endswith("M"):
        mult = 1_000_000
        text = text[:-1]
    try:
        return int(float(text) * mult)
    except ValueError:
        return 0


def parse_telegram_embed_html(html_text: str) -> dict[str, object]:
    """Extract timestamp, view count, channel name, text, and links from a t.me embed page."""
    text_m = _TG_MSG_TEXT_RE.search(html_text)
    raw_msg = text_m.group(1) if text_m else ""
    clean_text = re.sub(r"\s+", " ", unescape(_TAG_RE.sub(" ", raw_msg))).strip()
    links = extract_urls_from_text(unescape(raw_msg))

    views_m = _TG_VIEWS_RE.search(html_text)
    views = parse_compact_count(views_m.group(1)) if views_m else 0

    time_m = _TG_TIME_RE.search(html_text)
    published_at = time_m.group(1).strip() if time_m else None

    owner_m = _TG_TITLE_RE.search(html_text)
    owner = re.sub(r"\s+", " ", unescape(_TAG_RE.sub(" ", owner_m.group(1)))).strip() if owner_m else ""

    return {
        "text": clean_text,
        "views": views,
        "published_at": published_at,
        "owner": owner,
        "links": links,
    }


def parse_telegram_channel_search_html(html_text: str, channel: str) -> list[dict[str, object]]:
    """Extract matching posts from https://t.me/s/<channel>?q=<query>."""
    posts: list[dict[str, object]] = []
    # Split cleanly on each message container
    chunks = re.split(r'(?=<div class="tgme_widget_message\b)', html_text or "")
    for chunk in chunks[1:]:
        post_m = _TG_DATA_POST_RE.search(chunk)
        if not post_m:
            continue
        post_ref = post_m.group(1).strip()  # e.g. malwr/10390
        info = parse_telegram_embed_html(chunk)
        if not info["text"]:
            continue
        info["url"] = f"https://t.me/{post_ref}"
        info["channel"] = channel
        posts.append(info)
    return posts


async def enrich_telegram_mentions(
    mentions: list[Mention],
    client: httpx.AsyncClient,
    user_agent: str,
    timeout: float = 12.0,
) -> None:
    """Fetch public t.me/<channel>/<id>?embed=1 previews to populate exact dates, views & links."""
    for m in mentions:
        if m.platform != "telegram":
            continue
        parsed = urlparse(m.canonical_url)
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) < 2 or not parts[1].isdigit():
            continue
        channel, msg_id = parts[0], parts[1]
        embed_url = f"https://t.me/{channel}/{msg_id}?embed=1&mode=tme"
        try:
            resp = await client.get(
                embed_url,
                headers={"User-Agent": user_agent},
                timeout=min(timeout, 10.0),
            )
            if resp.status_code != 200:
                continue
        except httpx.HTTPError:
            continue

        info = parse_telegram_embed_html(resp.text)
        if info["published_at"] and not m.published_at:
            m.published_at = str(info["published_at"])
        if info["views"]:
            m.views = max(m.views, int(info["views"]))
        if info["text"]:
            text_val = str(info["text"])
            if len(text_val) > len(m.snippet):
                m.snippet = text_val[:400]
            if not m.title or m.title.startswith("http"):
                m.title = f"[Telegram @{channel}] {text_val[:90]}"
        if info["owner"] and not m.author:
            m.author = f"@{channel}"
        for link in info["links"]:
            if link not in m.outbound_links:
                m.outbound_links.append(str(link))


class TelegramCollector(BaseCollector):
    name = "telegram"
    label = "Telegram Public"
    description = "Searches public t.me/s/ tech & security channels + enriches timestamps & views"
    default_interval_seconds = 1800

    async def collect(self, target: RepoTarget, ctx: CollectorContext) -> CollectorResult:
        mentions: list[Mention] = []
        seen: set[str] = set()
        channels = ctx.config.telegram_channels or []
        if not channels:
            return CollectorResult(mentions=[])

        query = target.repo
        for channel in channels:
            ch = channel.strip().lstrip("@")
            if not ch:
                continue
            try:
                resp = await ctx.client.get(
                    f"https://t.me/s/{ch}",
                    params={"q": query},
                    headers={"User-Agent": ctx.config.user_agent},
                    timeout=min(ctx.config.request_timeout, 10.0),
                )
                if resp.status_code != 200:
                    continue
            except httpx.HTTPError:
                continue

            for post in parse_telegram_channel_search_html(resp.text, ch):
                url = str(post["url"])
                canon = normalize_url(url)
                if not canon or canon in seen:
                    continue
                seen.add(canon)
                text_val = str(post["text"])
                mentions.append(
                    Mention(
                        url=url,
                        canonical_url=canon,
                        platform="telegram",
                        source_collector=self.name,
                        title=f"[Telegram @{ch}] {text_val[:95]}",
                        snippet=text_val[:400],
                        author=f"@{ch}",
                        published_at=str(post["published_at"]) if post["published_at"] else None,
                        views=int(post["views"] or 0),
                        outbound_links=[str(u) for u in post["links"]],
                        matched_query=query,
                    )
                )

        return CollectorResult(mentions=mentions)

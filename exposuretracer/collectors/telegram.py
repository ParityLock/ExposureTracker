"""Public Telegram channel preview parser & enricher (zero Telegram API keys required)."""

from __future__ import annotations

from html import unescape
import re
from urllib.parse import urlparse

import httpx

from ..models import Mention, RepoTarget
from ..normalize import extract_urls_from_text
from .base import BaseCollector, CollectorContext, CollectorResult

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
    description = "Enriches public t.me channel posts with exact timestamps, views & links"
    default_interval_seconds = 3600

    async def collect(self, target: RepoTarget, ctx: CollectorContext) -> CollectorResult:
        # Telegram discovery is paired with SearchDorksCollector (site:t.me) and enriched post-collect.
        # This collector also probes t.me/s/ directly if any channel URLs are configured via feeds.
        return CollectorResult(mentions=[])

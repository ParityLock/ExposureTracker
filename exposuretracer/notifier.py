"""Watch Mode alert delivery via Discord Webhook and Telegram Bot API."""

from __future__ import annotations

import httpx

from .config import TracerConfig
from .models import Mention, RepoTarget


def format_alert_text(target: RepoTarget, new_mentions: list[Mention]) -> str:
    """Format a compact plain-text / Markdown alert for new mentions."""
    lines = [
        f"ExposureTracer Alert: {len(new_mentions)} new mention(s) for {target.full_name}",
        "",
    ]
    for m in new_mentions[:8]:
        eng = f"likes:{m.likes} comments:{m.comments} reposts:{m.reposts}"
        lines.append(
            f"- [{m.platform.upper()}] {m.title[:80]} (score {m.exposure_score:.1f} | {eng})\n  {m.canonical_url}"
        )
    if len(new_mentions) > 8:
        lines.append(f"...and {len(new_mentions) - 8} more mention(s).")
    return "\n".join(lines)


async def send_discord_alert(
    webhook_url: str,
    target: RepoTarget,
    new_mentions: list[Mention],
    client: httpx.AsyncClient,
    timeout: float = 12.0,
) -> bool:
    """Post a rich embed notification to a Discord webhook."""
    if not webhook_url or not new_mentions:
        return False

    fields = []
    for m in new_mentions[:8]:
        val = (
            f"Author: `{m.author or 'unknown'}` | Score: **{m.exposure_score:.1f}** "
            f"| Engagement: {m.likes}/{m.comments}/{m.reposts}\n[Open mention]({m.canonical_url})"
        )
        fields.append(
            {
                "name": f"[{m.platform.upper()}] {m.title[:95]}",
                "value": val[:1024],
                "inline": False,
            }
        )

    payload = {
        "username": "ExposureTracer",
        "embeds": [
            {
                "title": f"New Exposure Detected: {target.full_name}",
                "url": target.canonical_url,
                "description": f"Found **{len(new_mentions)}** new mention(s) since last check.",
                "color": 0x38BDF8,
                "fields": fields,
            }
        ],
    }

    try:
        resp = await client.post(webhook_url, json=payload, timeout=timeout)
        return 200 <= resp.status_code < 300
    except httpx.HTTPError:
        return False


async def send_telegram_alert(
    bot_token: str,
    chat_id: str,
    target: RepoTarget,
    new_mentions: list[Mention],
    client: httpx.AsyncClient,
    timeout: float = 12.0,
) -> bool:
    """Send a Telegram Bot API alert message."""
    if not bot_token or not chat_id or not new_mentions:
        return False

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": format_alert_text(target, new_mentions)[:4000],
        "disable_web_page_preview": True,
    }
    try:
        resp = await client.post(url, json=payload, timeout=timeout)
        return 200 <= resp.status_code < 300
    except httpx.HTTPError:
        return False


async def dispatch_alerts(
    config: TracerConfig,
    target: RepoTarget,
    new_mentions: list[Mention],
    client: httpx.AsyncClient,
) -> dict[str, bool]:
    """Send configured Watch Mode notifications and return delivery results."""
    results: dict[str, bool] = {}
    if config.discord_webhook_url:
        results["discord"] = await send_discord_alert(
            config.discord_webhook_url, target, new_mentions, client, config.request_timeout
        )
    if config.telegram_bot_token and config.telegram_chat_id:
        results["telegram"] = await send_telegram_alert(
            config.telegram_bot_token,
            config.telegram_chat_id,
            target,
            new_mentions,
            client,
            config.request_timeout,
        )
    return results

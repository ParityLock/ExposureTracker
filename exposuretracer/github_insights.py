"""GitHub Traffic API (referrers) & Stargazers velocity timeline."""

from __future__ import annotations

from collections import Counter
from typing import Any

import httpx

from .config import TracerConfig
from .models import RepoTarget, parse_iso_datetime


async def fetch_github_insights(
    target: RepoTarget,
    client: httpx.AsyncClient,
    config: TracerConfig,
) -> tuple[dict[str, int], list[dict[str, Any]]]:
    """Fetch daily stargazer velocity and (if authorized as owner) 14-day traffic referrers.

    Returns:
        (star_history_by_date, github_referrers)
    """
    if not config.include_github_insights:
        return {}, []

    headers = {
        "User-Agent": config.user_agent,
        "Accept": "application/vnd.github+json",
    }
    if config.github_token:
        headers["Authorization"] = f"Bearer {config.github_token}"

    star_history = await _fetch_star_history(target, client, config, headers)
    referrers = await _fetch_traffic_referrers(target, client, config, headers)
    return star_history, referrers


async def _fetch_star_history(
    target: RepoTarget,
    client: httpx.AsyncClient,
    config: TracerConfig,
    base_headers: dict[str, str],
) -> dict[str, int]:
    """Fetch stargazer timestamps (bounded by max_stargazer_pages) bucketed by YYYY-MM-DD."""
    headers = dict(base_headers)
    headers["Accept"] = "application/vnd.github.star+json"

    per_page = 100
    max_pages = max(1, min(config.max_stargazer_pages, 30))

    # If repo has many stars, prioritize the most recent pages so fresh spikes are captured
    start_page = 1
    if target.stars > per_page * max_pages:
        total_pages = (target.stars + per_page - 1) // per_page
        start_page = max(1, total_pages - max_pages + 1)

    counts: Counter[str] = Counter()
    for page in range(start_page, start_page + max_pages):
        url = (
            f"https://api.github.com/repos/{target.owner}/{target.repo}/stargazers"
            f"?per_page={per_page}&page={page}"
        )
        try:
            resp = await client.get(url, headers=headers, timeout=config.request_timeout)
            if resp.status_code != 200:
                break
            items = resp.json()
        except (httpx.HTTPError, ValueError):
            break

        if not isinstance(items, list) or not items:
            break

        for entry in items:
            if not isinstance(entry, dict):
                continue
            dt = parse_iso_datetime(entry.get("starred_at"))
            if dt:
                counts[dt.strftime("%Y-%m-%d")] += 1

        if len(items) < per_page:
            break

    return dict(sorted(counts.items()))


async def _fetch_traffic_referrers(
    target: RepoTarget,
    client: httpx.AsyncClient,
    config: TracerConfig,
    base_headers: dict[str, str],
) -> list[dict[str, Any]]:
    """Fetch GitHub Insights /traffic/referrers (requires push/admin PAT on target repo)."""
    if not config.github_token:
        return []

    url = f"https://api.github.com/repos/{target.owner}/{target.repo}/traffic/referrers"
    try:
        resp = await client.get(url, headers=base_headers, timeout=config.request_timeout)
        if resp.status_code != 200:
            return []
        data = resp.json()
    except (httpx.HTTPError, ValueError):
        return []

    if not isinstance(data, list):
        return []

    referrers: list[dict[str, Any]] = []
    for row in data:
        if not isinstance(row, dict):
            continue
        referrers.append(
            {
                "referrer": str(row.get("referrer") or ""),
                "count": int(row.get("count") or 0),
                "uniques": int(row.get("uniques") or 0),
            }
        )
    return referrers

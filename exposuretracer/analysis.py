"""Exposure scoring, Patient Zero detection, traffic estimation, and star-spike correlation."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from .models import (
    Mention,
    RepoTarget,
    StarSpike,
    TrafficSourceEstimate,
    parse_iso_datetime,
)

# Relative platform reach multipliers reflecting typical GitHub click-through rates
_PLATFORM_WEIGHTS: dict[str, float] = {
    "hackernews": 2.4,
    "reddit": 1.9,
    "x": 1.7,
    "linkedin": 1.6,
    "youtube": 1.8,
    "telegram": 1.5,
    "bluesky": 1.3,
    "lobsters": 1.5,
    "devto": 1.3,
    "github": 1.2,
    "producthunt": 2.0,
    "substack": 1.5,
    "medium": 1.2,
    "habr": 1.6,
    "mastodon": 1.1,
    "rss": 1.1,
    "web": 1.0,
}

_REFERRER_TO_PLATFORM: dict[str, str] = {
    "news.ycombinator.com": "hackernews",
    "reddit.com": "reddit",
    "old.reddit.com": "reddit",
    "t.co": "x",
    "x.com": "x",
    "twitter.com": "x",
    "lnkd.in": "linkedin",
    "linkedin.com": "linkedin",
    "bsky.app": "bluesky",
    "youtube.com": "youtube",
    "youtu.be": "youtube",
    "dev.to": "devto",
    "lobste.rs": "lobsters",
    "t.me": "telegram",
    "github.com": "github",
    "medium.com": "medium",
    "habr.com": "habr",
}


def _clean_handle(val: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (val or "").lower().lstrip("@").replace("u/", ""))


def calculate_exposure_score(mention: Mention, target: RepoTarget) -> float:
    """Compute a transparent, log-scaled exposure score for a single mention."""
    weight = _PLATFORM_WEIGHTS.get(mention.platform, 1.0)
    likes = max(0, int(mention.likes))
    comments = max(0, int(mention.comments))
    reposts = max(0, int(mention.reposts))
    views = max(0, int(mention.views))
    reach = max(0, int(mention.author_reach))

    engagement_raw = (
        likes * 1.0
        + comments * 2.2
        + reposts * 3.0
        + (views / 120.0)
        + (reach / 500.0)
    )
    base = 4.0 + 11.5 * math.log1p(engagement_raw)

    # Direct link to GitHub drives higher click-through than name-only mentions
    direct_bonus = 1.25 if "direct_github_url" in mention.confidence_reasons else 1.0
    conf_mult = {"high": 1.0, "medium": 0.85, "low": 0.65}.get(mention.confidence, 0.5)

    score = base * weight * direct_bonus * conf_mult
    return round(score, 2)


def sort_timeline(mentions: list[Mention]) -> list[Mention]:
    """Sort mentions chronologically (dated ascending first, undated sorted by exposure descending)."""
    def _key(m: Mention) -> tuple[int, float, float]:
        dt = parse_iso_datetime(m.published_at)
        if dt is not None:
            return (0, dt.timestamp(), -m.exposure_score)
        return (1, float("inf"), -m.exposure_score)

    return sorted(mentions, key=_key)


def identify_patient_zero(
    mentions: list[Mention],
    target: RepoTarget,
) -> tuple[Mention | None, Mention | None]:
    """Identify earliest overall mention (Patient Zero) and earliest non-author organic mention."""
    owner_clean = _clean_handle(target.owner)
    for m in mentions:
        m.is_patient_zero = False
        author_clean = _clean_handle(m.author)
        m.is_author_self_post = bool(
            owner_clean and author_clean and (author_clean == owner_clean)
        )

    dated = [m for m in mentions if parse_iso_datetime(m.published_at) is not None]
    if not dated:
        if not mentions:
            return None, None
        first = max(mentions, key=lambda x: x.exposure_score)
        first.is_patient_zero = True
        return first, (None if first.is_author_self_post else first)

    dated.sort(key=lambda m: (parse_iso_datetime(m.published_at).timestamp(), -m.exposure_score))  # type: ignore[union-attr]
    patient_zero = dated[0]
    patient_zero.is_patient_zero = True

    organic = next((m for m in dated if not m.is_author_self_post), None)
    return patient_zero, organic


def estimate_traffic_sources(
    mentions: list[Mention],
    github_referrers: list[dict[str, Any]] | None = None,
) -> list[TrafficSourceEstimate]:
    """Aggregate likely traffic sources across platforms and blend with GitHub Referrers if present."""
    by_platform: dict[str, list[Mention]] = defaultdict(list)
    for m in mentions:
        by_platform[m.platform].append(m)

    ref_views: dict[str, int] = defaultdict(int)
    ref_uniques: dict[str, int] = defaultdict(int)
    for row in github_referrers or []:
        host = str(row.get("referrer") or "").lower().strip()
        plat = _REFERRER_TO_PLATFORM.get(host, "web")
        ref_views[plat] += int(row.get("count") or 0)
        ref_uniques[plat] += int(row.get("uniques") or 0)

    all_platforms = set(by_platform.keys()) | set(ref_views.keys())
    raw_totals: dict[str, float] = {}
    for plat in all_platforms:
        social_exp = sum(m.exposure_score for m in by_platform.get(plat, []))
        # Boost with real GitHub referrer uniques when owner PAT was supplied
        gh_boost = ref_uniques.get(plat, 0) * 1.5
        raw_totals[plat] = social_exp + gh_boost

    grand_total = sum(raw_totals.values()) or 1.0
    estimates: list[TrafficSourceEstimate] = []
    for plat in all_platforms:
        plat_mentions = by_platform.get(plat, [])
        top_m = max(plat_mentions, key=lambda x: x.exposure_score) if plat_mentions else None
        total_exp = raw_totals[plat]
        estimates.append(
            TrafficSourceEstimate(
                platform=plat,
                mention_count=len(plat_mentions),
                total_exposure=round(total_exp, 2),
                share_percent=round((total_exp / grand_total) * 100.0, 1),
                top_mention_url=top_m.canonical_url if top_m else "",
                github_referrer_views=ref_views.get(plat, 0),
                github_referrer_uniques=ref_uniques.get(plat, 0),
            )
        )

    estimates.sort(key=lambda e: (-e.total_exposure, -e.mention_count, e.platform))
    return estimates


def correlate_star_spikes(
    star_history: dict[str, int],
    mentions: list[Mention],
) -> list[StarSpike]:
    """Detect daily GitHub star spikes and correlate them with mentions published in [-48h, +12h]."""
    if len(star_history) < 3:
        return []

    values = list(star_history.values())
    mean = sum(values) / len(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    std = math.sqrt(variance)

    spikes: list[StarSpike] = []
    for date_str, gained in sorted(star_history.items()):
        if gained < 3:
            continue
        z = (gained - mean) / std if std > 0.0 else (2.5 if gained >= max(5, mean * 2) else 0.0)
        if z < 1.3 and gained < max(8, mean * 2.5):
            continue

        try:
            day_dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            continue

        win_start = day_dt - timedelta(hours=48)
        win_end = day_dt + timedelta(hours=36)
        correlated: list[str] = []
        for m in sorted(mentions, key=lambda x: -x.exposure_score):
            mdt = parse_iso_datetime(m.published_at)
            if mdt and win_start <= mdt <= win_end:
                correlated.append(m.mention_id)

        spikes.append(
            StarSpike(
                date=date_str,
                stars_gained=gained,
                baseline_avg=mean,
                z_score=z,
                correlated_mention_ids=correlated[:5],
            )
        )

    spikes.sort(key=lambda s: (-s.stars_gained, s.date))
    return spikes

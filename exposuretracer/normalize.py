"""URL canonicalization, platform classification, link extraction, and exact deduplication."""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from .models import Mention, parse_iso_datetime

_TRACKING_PARAM_PREFIXES = ("utm_", "mtm_", "pk_", "mc_")
_TRACKING_PARAMS = {
    "ref",
    "ref_src",
    "ref_url",
    "fbclid",
    "gclid",
    "dclid",
    "msclkid",
    "igshid",
    "si",
    "s",
    "t",
    "trk",
    "trkemail",
    "lipi",
    "feature",
    "context",
    "share_id",
    "rdt",
}

_URL_REGEX = re.compile(r"https?://[^\s<>\"'\)\]]+", re.IGNORECASE)

_PLATFORM_DOMAINS: list[tuple[tuple[str, ...], str]] = [
    (("news.ycombinator.com",), "hackernews"),
    (("reddit.com", "redd.it"), "reddit"),
    (("x.com", "twitter.com", "t.co"), "x"),
    (("linkedin.com", "lnkd.in"), "linkedin"),
    (("bsky.app", "bsky.social"), "bluesky"),
    (("github.com", "gist.github.com"), "github"),
    (("dev.to",), "devto"),
    (("lobste.rs",), "lobsters"),
    (("t.me", "telegram.me", "telegram.dog", "tgstat.com"), "telegram"),
    (("facebook.com", "fb.com"), "facebook"),
    (("youtube.com", "youtu.be"), "youtube"),
    (("medium.com",), "medium"),
    (("substack.com",), "substack"),
    (("producthunt.com",), "producthunt"),
    (("hashnode.dev", "hashnode.com"), "hashnode"),
    (("habr.com",), "habr"),
    (("mastodon.social", "fosstodon.org", "hachyderm.io", "infosec.exchange"), "mastodon"),
]


def detect_platform(url: str, fallback: str = "web") -> str:
    """Classify a URL into a normalized platform name."""
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return fallback
    if not host:
        return fallback
    for prefix in ("www.", "m.", "mobile.", "old.", "np.", "amp."):
        if host.startswith(prefix):
            host = host[len(prefix) :]
    for domains, platform in _PLATFORM_DOMAINS:
        for domain in domains:
            if host == domain or host.endswith(f".{domain}"):
                return platform
    return fallback


def normalize_url(url: str) -> str:
    """Canonicalize a URL for reliable deduplication."""
    raw = (url or "").strip()
    if not raw:
        return ""
    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw
    try:
        parsed = urlparse(raw)
    except ValueError:
        return raw

    scheme = "https"
    host = (parsed.hostname or "").lower()
    for prefix in ("www.", "m.", "mobile.", "old.", "np.", "amp."):
        if host.startswith(prefix):
            host = host[len(prefix) :]

    if host == "twitter.com":
        host = "x.com"
    elif host == "youtu.be" and parsed.path.strip("/"):
        vid = parsed.path.strip("/").split("/")[0]
        return f"https://youtube.com/watch?v={vid}"

    port = parsed.port
    netloc = host
    if port and port not in (80, 443):
        netloc = f"{host}:{port}"

    path = re.sub(r"/{2,}", "/", parsed.path or "")
    if path != "/":
        path = path.rstrip("/")

    # Normalize Telegram public preview /s/<channel>/<id> to /<channel>/<id>
    if host in ("t.me", "telegram.me", "telegram.dog") and path.startswith("/s/"):
        host = "t.me"
        netloc = "t.me"
        path = path[2:]

    # Normalize Reddit comment/submission trailing slugs when ID is present
    if host == "reddit.com":
        m = re.match(r"^(/r/[^/]+/comments/[a-z0-9]+)(?:/[^/]*)?$", path, re.IGNORECASE)
        if m:
            path = m.group(1).lower()

    # Strip tracking query parameters
    kept_params: list[tuple[str, str]] = []
    for key, val in parse_qsl(parsed.query, keep_blank_values=False):
        kl = key.lower()
        if kl in _TRACKING_PARAMS or kl.startswith(_TRACKING_PARAM_PREFIXES):
            continue
        kept_params.append((key, val))
    kept_params.sort()
    query = urlencode(kept_params)

    return urlunparse((scheme, netloc, path, "", query, ""))


def extract_urls_from_text(text: str) -> list[str]:
    """Extract and lightly clean HTTP(S) URLs from freeform text."""
    if not text:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for match in _URL_REGEX.findall(text):
        cleaned = match.rstrip(".,;:!?\"'\\)]}")
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            found.append(cleaned)
    return found


def extract_author_from_url(url: str, platform: str) -> str:
    """Infer an author handle from well-known URL patterns."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return ""
    parts = [p for p in parsed.path.split("/") if p]
    if platform == "x" and len(parts) >= 3 and parts[1].lower() == "status":
        return f"@{parts[0]}"
    if platform == "bluesky" and len(parts) >= 2 and parts[0] == "profile":
        return f"@{parts[1]}"
    if platform == "telegram":
        if len(parts) >= 2 and parts[0] == "s":
            return f"@{parts[1]}"
        if len(parts) >= 1:
            return f"@{parts[0]}"
    if platform == "linkedin" and len(parts) >= 2 and parts[0] in ("posts", "in"):
        slug = parts[1].split("_")[0]
        return slug
    if platform == "devto" and len(parts) >= 2:
        return f"@{parts[0]}"
    if platform == "github" and len(parts) >= 1:
        return parts[0]
    return ""


def deduplicate_mentions(mentions: list[Mention]) -> list[Mention]:
    """Merge exact canonical-URL duplicates, preserving best metadata and earliest timestamp."""
    by_canonical: dict[str, Mention] = {}

    for item in mentions:
        canon = normalize_url(item.canonical_url or item.url)
        if not canon:
            continue
        item.canonical_url = canon
        if not item.platform or item.platform == "web":
            item.platform = detect_platform(canon, fallback=item.platform or "web")
        if not item.author:
            item.author = extract_author_from_url(item.url, item.platform)
        if not item.collectors_seen:
            item.collectors_seen = [item.source_collector]

        existing = by_canonical.get(canon)
        if existing is None:
            by_canonical[canon] = item
            continue

        # Merge duplicate into existing entry
        if item.url and item.url != existing.url and item.url not in existing.duplicate_urls:
            existing.duplicate_urls.append(item.url)
        for col in item.collectors_seen:
            if col not in existing.collectors_seen:
                existing.collectors_seen.append(col)

        # Keep the richer title and snippet
        if len(item.title) > len(existing.title):
            existing.title = item.title
        if len(item.snippet) > len(existing.snippet):
            existing.snippet = item.snippet
        if not existing.author and item.author:
            existing.author = item.author

        # Keep the earliest known publication timestamp
        dt_old = parse_iso_datetime(existing.published_at)
        dt_new = parse_iso_datetime(item.published_at)
        if dt_new and (dt_old is None or dt_new < dt_old):
            existing.published_at = item.published_at

        # Keep max engagement metrics
        existing.likes = max(existing.likes, item.likes)
        existing.comments = max(existing.comments, item.comments)
        existing.reposts = max(existing.reposts, item.reposts)
        existing.views = max(existing.views, item.views)
        existing.author_reach = max(existing.author_reach, item.author_reach)

        # Union outbound & resolved links
        for link in item.outbound_links:
            if link not in existing.outbound_links:
                existing.outbound_links.append(link)
        for link in item.resolved_links:
            if link not in existing.resolved_links:
                existing.resolved_links.append(link)

    return list(by_canonical.values())

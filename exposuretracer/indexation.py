"""Pre-scan search-engine indexation checker for the target GitHub repository URL."""

from __future__ import annotations

import asyncio
import base64
import re
import time
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from .config import TracerConfig
from .models import IndexCheckResult, RepoTarget

SEARCH_ENGINES: list[tuple[str, str]] = [
    ("google", "Google"),
    ("bing", "Bing"),
    ("duckduckgo", "DuckDuckGo"),
    ("brave", "Brave"),
    ("yahoo", "Yahoo"),
    ("mojeek", "Mojeek"),
    ("wayback", "Wayback"),
]

_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

_HREF_RE = re.compile(r'href=["\']([^"\']+)["\']', re.IGNORECASE)
_CITE_RE = re.compile(r"<cite[^>]*>(.*?)</cite>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_YAHOO_RU_RE = re.compile(r"/RU=([^/]+)/RK=", re.IGNORECASE)

_BOT_GATE_MARKERS = (
    "google.com/sorry",
    "detected unusual traffic",
    "unusual traffic from your computer",
    "g-recaptcha",
    "cf-turnstile",
    "captcha-delivery",
    "verify you are human",
    "enablejs",
    "are you a robot",
    "hcaptcha",
)

IndexEventCallback = Callable[[str, dict[str, Any]], None]


def decode_bing_redirect(url: str) -> str:
    """Decode Bing's /ck/a?...&u=a1<base64> outbound redirect wrapper."""
    cleaned = (url or "").replace("&amp;", "&")
    if "bing.com/ck/a" not in cleaned.lower():
        return ""
    qs = parse_qs(urlparse(cleaned).query)
    u_val = (qs.get("u") or [""])[0]
    if not u_val.startswith("a1"):
        return ""
    b64 = u_val[2:]
    b64 += "=" * (-len(b64) % 4)
    try:
        decoded = base64.urlsafe_b64decode(b64).decode("utf-8", errors="ignore").strip()
    except Exception:
        return ""
    return decoded if decoded.startswith(("http://", "https://")) else ""


def _normalize_cite_to_url(cite_text: str) -> str:
    """Convert breadcrumb cites like 'https://github.com › ParityLock › VoidBox' into a URL."""
    plain = _TAG_RE.sub("", cite_text or "").strip()
    if not plain:
        return ""
    plain = re.sub(r"\s*[›»>]\s*", "/", plain)
    plain = re.sub(r"\s+", "", plain)
    if plain.startswith("github.com/"):
        plain = "https://" + plain
    return plain


def _matches_target_repo_url(candidate_url: str, target: RepoTarget) -> bool:
    """Return True if candidate_url is an actual github.com/<owner>/<repo> result link."""
    if not candidate_url:
        return False
    raw = candidate_url.strip().replace("&amp;", "&")
    if raw.startswith("//"):
        raw = "https:" + raw

    # Unwrap common search-engine redirect wrappers
    if "bing.com/ck/a" in raw.lower():
        decoded = decode_bing_redirect(raw)
        if not decoded:
            return False
        raw = decoded
    elif "duckduckgo.com/l/" in raw:
        qs = parse_qs(urlparse(raw).query)
        if qs.get("uddg"):
            raw = unquote(qs["uddg"][0])
    elif "/url?" in raw and "google." in raw:
        qs = parse_qs(urlparse(raw).query)
        for key in ("q", "url"):
            if qs.get(key):
                raw = unquote(qs[key][0])
                break
    elif "/RU=" in raw and "yahoo.com" in raw:
        m = _YAHOO_RU_RE.search(raw)
        if m:
            raw = unquote(m.group(1))

    try:
        parsed = urlparse(raw)
    except ValueError:
        return False

    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host != "github.com":
        return False

    parts = [p.lower() for p in parsed.path.split("/") if p]
    if len(parts) < 2:
        return False
    return parts[0] == target.owner.lower() and parts[1] == target.repo.lower()


def _find_matching_href(html_text: str, target: RepoTarget) -> str:
    """Inspect real result anchor hrefs and <cite> tags (ignoring query echo in search inputs)."""
    for href in _HREF_RE.findall(html_text or ""):
        lower_href = href.lower()
        if any(
            skip in lower_href
            for skip in (
                "site%3agithub.com",
                "site:github.com",
                "search?q=",
                "search?p=",
                "/preferences",
                "accounts.google.com",
                "support.google.com",
            )
        ):
            if not any(
                wrap in lower_href
                for wrap in ("uddg=", "/url?q=", "/url?url=", "/ru=", "bing.com/ck/a")
            ):
                continue
        if _matches_target_repo_url(href, target):
            return target.canonical_url

    for raw_cite in _CITE_RE.findall(html_text or ""):
        cite_url = _normalize_cite_to_url(raw_cite)
        if _matches_target_repo_url(cite_url, target):
            return target.canonical_url

    return ""


def _looks_like_bot_gate(status_code: int, html_text: str, final_url: str = "") -> bool:
    if status_code in (202, 403, 429, 500, 503):
        return True
    lower = (html_text or "").lower()
    if "google.com/sorry" in (final_url or "").lower():
        return True
    return any(marker in lower for marker in _BOT_GATE_MARKERS)


async def _check_google(
    target: RepoTarget,
    client: httpx.AsyncClient,
    config: TracerConfig,
) -> IndexCheckResult:
    t0 = time.perf_counter()
    queries = [f"site:github.com/{target.full_name}", f'"{target.full_name}" site:github.com']

    if config.serper_api_key:
        for query in queries:
            try:
                resp = await client.post(
                    "https://google.serper.dev/search",
                    json={"q": query, "num": 5},
                    headers={"X-API-KEY": config.serper_api_key, "Content-Type": "application/json"},
                    timeout=min(config.request_timeout, 10.0),
                )
                dur = int((time.perf_counter() - t0) * 1000)
                if resp.status_code == 200:
                    items = (resp.json() or {}).get("organic") or []
                    for item in items:
                        link = str((item or {}).get("link") or "")
                        if _matches_target_repo_url(link, target):
                            return IndexCheckResult(
                                "google", "Google", "indexed", dur, link, "Verified via Serper API"
                            )
                else:
                    return IndexCheckResult(
                        "google", "Google", "unknown", dur, "", f"Serper HTTP {resp.status_code}"
                    )
            except (httpx.HTTPError, ValueError) as exc:
                dur = int((time.perf_counter() - t0) * 1000)
                return IndexCheckResult("google", "Google", "unknown", dur, "", str(exc)[:100])
        dur = int((time.perf_counter() - t0) * 1000)
        return IndexCheckResult("google", "Google", "not_indexed", dur, "", "Not in Google index (Serper)")

    try:
        resp = await client.get(
            "https://www.google.com/search",
            params={"q": queries[0], "hl": "en", "num": "5"},
            headers=_BROWSER_HEADERS,
            timeout=min(config.request_timeout, 10.0),
        )
        dur = int((time.perf_counter() - t0) * 1000)
        if _looks_like_bot_gate(resp.status_code, resp.text, str(resp.url)):
            return IndexCheckResult(
                "google",
                "Google",
                "unknown",
                dur,
                "",
                "Anti-bot verification required (add SERPER_API_KEY in Settings for reliable Google checks)",
            )
        if resp.status_code != 200:
            return IndexCheckResult("google", "Google", "unknown", dur, "", f"HTTP {resp.status_code}")
        matched = _find_matching_href(resp.text, target)
        if matched:
            return IndexCheckResult("google", "Google", "indexed", dur, matched, "Indexed on Google")
        return IndexCheckResult("google", "Google", "not_indexed", dur, "", "Not indexed on Google")
    except httpx.HTTPError as exc:
        dur = int((time.perf_counter() - t0) * 1000)
        return IndexCheckResult("google", "Google", "unknown", dur, "", str(exc)[:100])


async def _check_bing(
    target: RepoTarget,
    client: httpx.AsyncClient,
    config: TracerConfig,
) -> IndexCheckResult:
    t0 = time.perf_counter()
    queries = [
        f'site:github.com "{target.owner}/{target.repo}"',
        f"github.com/{target.owner}/{target.repo}",
    ]
    saw_decoy = False
    for query in queries:
        try:
            resp = await client.get(
                "https://www.bing.com/search",
                params={"q": query, "setlang": "en"},
                headers=_BROWSER_HEADERS,
                timeout=min(config.request_timeout, 10.0),
            )
            dur = int((time.perf_counter() - t0) * 1000)
            if _looks_like_bot_gate(resp.status_code, resp.text, str(resp.url)):
                return IndexCheckResult("bing", "Bing", "unknown", dur, "", "Blocked or rate-limited by Bing")
            if resp.status_code != 200:
                return IndexCheckResult("bing", "Bing", "unknown", dur, "", f"HTTP {resp.status_code}")
            matched = _find_matching_href(resp.text, target)
            if matched:
                return IndexCheckResult("bing", "Bing", "indexed", dur, matched, "Indexed on Bing")

            # Detect Bing's silent anti-bot decoy response (returns unrelated results with zero query terms)
            cites = _CITE_RE.findall(resp.text)
            if cites and not any(
                (target.owner.lower() in c.lower() or target.repo.lower() in c.lower() or "github.com" in c.lower())
                for c in cites[:5]
            ):
                saw_decoy = True
        except httpx.HTTPError as exc:
            dur = int((time.perf_counter() - t0) * 1000)
            return IndexCheckResult("bing", "Bing", "unknown", dur, "", str(exc)[:100])

    dur = int((time.perf_counter() - t0) * 1000)
    if saw_decoy:
        return IndexCheckResult(
            "bing",
            "Bing",
            "unknown",
            dur,
            "",
            "Bing returned bot-filtered results to headless HTTP (check in browser or configure Search API key)",
        )
    return IndexCheckResult("bing", "Bing", "not_indexed", dur, "", "Not indexed on Bing")


async def _check_duckduckgo(
    target: RepoTarget,
    client: httpx.AsyncClient,
    config: TracerConfig,
) -> IndexCheckResult:
    t0 = time.perf_counter()
    query = f'site:github.com "{target.full_name}"'
    try:
        resp = await client.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query, "kl": "wt-wt"},
            headers=_BROWSER_HEADERS,
            timeout=min(config.request_timeout, 10.0),
        )
        dur = int((time.perf_counter() - t0) * 1000)
        if _looks_like_bot_gate(resp.status_code, resp.text, str(resp.url)):
            return IndexCheckResult(
                "duckduckgo",
                "DuckDuckGo",
                "unknown",
                dur,
                "",
                f"Anti-bot challenge / rate limit (HTTP {resp.status_code})",
            )
        if resp.status_code != 200:
            return IndexCheckResult("duckduckgo", "DuckDuckGo", "unknown", dur, "", f"HTTP {resp.status_code}")
        matched = _find_matching_href(resp.text, target)
        if matched:
            return IndexCheckResult("duckduckgo", "DuckDuckGo", "indexed", dur, matched, "Indexed on DuckDuckGo")
        return IndexCheckResult("duckduckgo", "DuckDuckGo", "not_indexed", dur, "", "Not indexed on DuckDuckGo")
    except httpx.HTTPError as exc:
        dur = int((time.perf_counter() - t0) * 1000)
        return IndexCheckResult("duckduckgo", "DuckDuckGo", "unknown", dur, "", str(exc)[:100])


async def _check_brave(
    target: RepoTarget,
    client: httpx.AsyncClient,
    config: TracerConfig,
) -> IndexCheckResult:
    t0 = time.perf_counter()
    queries = [f'site:github.com "{target.full_name}"', f'"github.com/{target.full_name}"']

    if config.brave_api_key:
        for query in queries:
            try:
                resp = await client.get(
                    "https://api.search.brave.com/res/v1/web/search",
                    params={"q": query, "count": 5},
                    headers={
                        "Accept": "application/json",
                        "X-Subscription-Token": config.brave_api_key,
                        "User-Agent": config.user_agent,
                    },
                    timeout=min(config.request_timeout, 10.0),
                )
                dur = int((time.perf_counter() - t0) * 1000)
                if resp.status_code == 200:
                    items = ((resp.json() or {}).get("web") or {}).get("results") or []
                    for item in items:
                        link = str((item or {}).get("url") or "")
                        if _matches_target_repo_url(link, target):
                            return IndexCheckResult(
                                "brave", "Brave", "indexed", dur, link, "Verified via Brave Search API"
                            )
                else:
                    return IndexCheckResult(
                        "brave", "Brave", "unknown", dur, "", f"Brave API HTTP {resp.status_code}"
                    )
            except (httpx.HTTPError, ValueError) as exc:
                dur = int((time.perf_counter() - t0) * 1000)
                return IndexCheckResult("brave", "Brave", "unknown", dur, "", str(exc)[:100])
        dur = int((time.perf_counter() - t0) * 1000)
        return IndexCheckResult("brave", "Brave", "not_indexed", dur, "", "Not in Brave index (API)")

    try:
        resp = await client.get(
            "https://search.brave.com/search",
            params={"q": queries[0]},
            headers=_BROWSER_HEADERS,
            timeout=min(config.request_timeout, 10.0),
        )
        dur = int((time.perf_counter() - t0) * 1000)
        if _looks_like_bot_gate(resp.status_code, resp.text, str(resp.url)):
            return IndexCheckResult(
                "brave", "Brave", "unknown", dur, "", "Anti-bot / rate limit (add BRAVE_API_KEY in Settings)"
            )
        if resp.status_code != 200:
            return IndexCheckResult("brave", "Brave", "unknown", dur, "", f"HTTP {resp.status_code}")
        matched = _find_matching_href(resp.text, target)
        if matched:
            return IndexCheckResult("brave", "Brave", "indexed", dur, matched, "Indexed on Brave Search")
        return IndexCheckResult("brave", "Brave", "not_indexed", dur, "", "Not indexed on Brave Search")
    except httpx.HTTPError as exc:
        dur = int((time.perf_counter() - t0) * 1000)
        return IndexCheckResult("brave", "Brave", "unknown", dur, "", str(exc)[:100])


async def _check_yahoo(
    target: RepoTarget,
    client: httpx.AsyncClient,
    config: TracerConfig,
) -> IndexCheckResult:
    t0 = time.perf_counter()
    query = f'site:github.com "{target.full_name}"'
    try:
        resp = await client.get(
            "https://search.yahoo.com/search",
            params={"p": query},
            headers=_BROWSER_HEADERS,
            timeout=min(config.request_timeout, 10.0),
        )
        dur = int((time.perf_counter() - t0) * 1000)
        if _looks_like_bot_gate(resp.status_code, resp.text, str(resp.url)):
            return IndexCheckResult("yahoo", "Yahoo", "unknown", dur, "", f"Blocked by Yahoo (HTTP {resp.status_code})")
        if resp.status_code != 200:
            return IndexCheckResult("yahoo", "Yahoo", "unknown", dur, "", f"HTTP {resp.status_code}")
        matched = _find_matching_href(resp.text, target)
        if matched:
            return IndexCheckResult("yahoo", "Yahoo", "indexed", dur, matched, "Indexed on Yahoo")
        return IndexCheckResult("yahoo", "Yahoo", "not_indexed", dur, "", "Not indexed on Yahoo")
    except httpx.HTTPError as exc:
        dur = int((time.perf_counter() - t0) * 1000)
        return IndexCheckResult("yahoo", "Yahoo", "unknown", dur, "", str(exc)[:100])


async def _check_mojeek(
    target: RepoTarget,
    client: httpx.AsyncClient,
    config: TracerConfig,
) -> IndexCheckResult:
    t0 = time.perf_counter()
    query = f'site:github.com "{target.full_name}"'
    try:
        resp = await client.get(
            "https://www.mojeek.com/search",
            params={"q": query},
            headers=_BROWSER_HEADERS,
            timeout=min(config.request_timeout, 10.0),
        )
        dur = int((time.perf_counter() - t0) * 1000)
        if _looks_like_bot_gate(resp.status_code, resp.text, str(resp.url)):
            return IndexCheckResult("mojeek", "Mojeek", "unknown", dur, "", f"Blocked by Mojeek (HTTP {resp.status_code})")
        if resp.status_code != 200:
            return IndexCheckResult("mojeek", "Mojeek", "unknown", dur, "", f"HTTP {resp.status_code}")
        matched = _find_matching_href(resp.text, target)
        if matched:
            return IndexCheckResult("mojeek", "Mojeek", "indexed", dur, matched, "Indexed on Mojeek")
        return IndexCheckResult("mojeek", "Mojeek", "not_indexed", dur, "", "Not indexed on Mojeek")
    except httpx.HTTPError as exc:
        dur = int((time.perf_counter() - t0) * 1000)
        return IndexCheckResult("mojeek", "Mojeek", "unknown", dur, "", str(exc)[:100])


async def _check_wayback(
    target: RepoTarget,
    client: httpx.AsyncClient,
    config: TracerConfig,
) -> IndexCheckResult:
    """Check Wayback Machine CDX open index (public API, zero bot gates)."""
    t0 = time.perf_counter()
    try:
        resp = await client.get(
            "https://web.archive.org/cdx/search/cdx",
            params={
                "url": f"github.com/{target.full_name}",
                "output": "json",
                "limit": "1",
                "fl": "timestamp,original,statuscode",
            },
            headers={"User-Agent": config.user_agent},
            timeout=min(config.request_timeout, 10.0),
        )
        dur = int((time.perf_counter() - t0) * 1000)
        if resp.status_code != 200:
            return IndexCheckResult("wayback", "Wayback", "unknown", dur, "", f"HTTP {resp.status_code}")
        rows = resp.json()
        if isinstance(rows, list) and len(rows) >= 2:
            ts = str(rows[1][0])
            snap_url = f"https://web.archive.org/web/{ts}/{target.canonical_url}"
            return IndexCheckResult(
                "wayback", "Wayback", "indexed", dur, snap_url, f"Archived snapshot ({ts[:8]})"
            )
        return IndexCheckResult("wayback", "Wayback", "not_indexed", dur, "", "Not archived in Wayback Machine")
    except (httpx.HTTPError, ValueError) as exc:
        dur = int((time.perf_counter() - t0) * 1000)
        return IndexCheckResult("wayback", "Wayback", "unknown", dur, "", str(exc)[:100])


_CHECKERS = [
    ("google", "Google", _check_google),
    ("bing", "Bing", _check_bing),
    ("duckduckgo", "DuckDuckGo", _check_duckduckgo),
    ("brave", "Brave", _check_brave),
    ("yahoo", "Yahoo", _check_yahoo),
    ("mojeek", "Mojeek", _check_mojeek),
    ("wayback", "Wayback", _check_wayback),
]


async def check_repo_indexation(
    target: RepoTarget,
    client: httpx.AsyncClient,
    config: TracerConfig,
    emit: IndexEventCallback | None = None,
) -> list[IndexCheckResult]:
    """Check in parallel whether major search engines have indexed the target GitHub URL."""

    async def _run_one(key: str, label: str, fn) -> IndexCheckResult:
        if emit:
            emit("index_check_start", {"engine": key, "label": label})
        res = await fn(target, client, config)
        if emit:
            emit("index_check_done", {"result": res})
        return res

    results = await asyncio.gather(*(_run_one(k, lbl, fn) for k, lbl, fn in _CHECKERS))
    return list(results)

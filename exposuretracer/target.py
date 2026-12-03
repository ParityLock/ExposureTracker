"""GitHub target URL parser, metadata fetcher, and query builder."""

from __future__ import annotations

import re
from urllib.parse import urlparse

import httpx

from .config import TracerConfig
from .models import RepoTarget

_OWNER_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def parse_repo_input(raw: str) -> RepoTarget:
    """Parse a GitHub URL or 'owner/repo' shorthand into a RepoTarget."""
    text = raw.strip()
    if not text:
        raise ValueError("Repository input cannot be empty.")

    owner = ""
    repo = ""

    if "://" in text or text.lower().startswith("github.com/"):
        normalized = text if "://" in text else f"https://{text}"
        parsed = urlparse(normalized)
        host = (parsed.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        if host != "github.com":
            raise ValueError(f"Expected a github.com repository URL, got host '{host}'.")
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) < 2:
            raise ValueError(f"Could not extract owner/repo from URL: {raw}")
        owner, repo = parts[0], parts[1]
    elif _OWNER_REPO_RE.match(text):
        owner, repo = text.split("/", 1)
    else:
        raise ValueError(
            f"Invalid repository specifier '{raw}'. Use 'owner/repo' or 'https://github.com/owner/repo'."
        )

    if repo.lower().endswith(".git"):
        repo = repo[:-4]

    if not owner or not repo:
        raise ValueError(f"Invalid owner/repo parsed from '{raw}'.")

    canonical_url = f"https://github.com/{owner}/{repo}"
    target = RepoTarget(owner=owner, repo=repo, canonical_url=canonical_url)
    target.queries = build_search_queries(target)
    return target


def build_search_queries(target: RepoTarget) -> list[str]:
    """Generate prioritized search queries for a GitHub repository."""
    queries: list[str] = [
        f"github.com/{target.owner}/{target.repo}",
        f"{target.owner}/{target.repo}",
    ]

    # Include homepage host/URL if it's a dedicated project site (not github.com itself)
    if target.homepage:
        hp = target.homepage.strip()
        if hp and not hp.startswith(("http://", "https://")):
            hp = f"https://{hp}"
        parsed = urlparse(hp)
        host = (parsed.hostname or "").lower()
        if host and host not in ("github.com", "www.github.com", "localhost", "127.0.0.1"):
            cleaned = f"{host}{parsed.path}".rstrip("/")
            if cleaned and cleaned not in queries:
                queries.append(cleaned)

    # Include standalone repo name if it looks distinctive enough (>= 6 chars or has separators/CamelCase)
    repo_name = target.repo.strip()
    is_distinctive = (
        len(repo_name) >= 7
        or "-" in repo_name
        or "_" in repo_name
        or (any(c.isupper() for c in repo_name[1:]) and any(c.islower() for c in repo_name))
    )
    if is_distinctive and repo_name.lower() not in {q.lower() for q in queries}:
        queries.append(repo_name)

    return queries


async def enrich_target_metadata(
    target: RepoTarget,
    client: httpx.AsyncClient,
    config: TracerConfig,
) -> RepoTarget:
    """Fetch public GitHub repository metadata (best-effort, never crashes on offline/403)."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": config.user_agent,
    }
    if config.github_token:
        headers["Authorization"] = f"Bearer {config.github_token}"

    api_url = f"https://api.github.com/repos/{target.owner}/{target.repo}"
    try:
        resp = await client.get(api_url, headers=headers, timeout=config.request_timeout)
        if resp.status_code != 200:
            return target
        data = resp.json()
    except (httpx.HTTPError, ValueError):
        return target

    if not isinstance(data, dict):
        return target

    # Adopt exact GitHub casing for owner/repo
    owner_obj = data.get("owner") or {}
    if isinstance(owner_obj, dict) and owner_obj.get("login"):
        target.owner = str(owner_obj["login"])
    if data.get("name"):
        target.repo = str(data["name"])
    target.canonical_url = f"https://github.com/{target.owner}/{target.repo}"
    target.description = str(data.get("description") or "").strip()
    target.homepage = str(data.get("homepage") or "").strip()
    target.language = str(data.get("language") or "").strip()
    target.created_at = data.get("created_at")
    target.stars = int(data.get("stargazers_count") or 0)
    target.forks = int(data.get("forks_count") or 0)
    target.open_issues = int(data.get("open_issues_count") or 0)
    topics = data.get("topics")
    if isinstance(topics, list):
        target.topics = [str(t).strip().lower() for t in topics if str(t).strip()]

    target.queries = build_search_queries(target)
    return target

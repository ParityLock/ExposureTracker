"""GitHub cross-repository mention collector (Issues, PRs, Repos, awesome-lists, Code)."""

from __future__ import annotations

import httpx

from ..models import Mention, RepoTarget
from ..normalize import extract_urls_from_text, normalize_url
from .base import BaseCollector, CollectorContext, CollectorResult


class GitHubMentionsCollector(BaseCollector):
    name = "github"
    label = "GitHub"
    description = "Mentions across GitHub Issues, PRs, repositories, and awesome-lists"
    default_interval_seconds = 2700

    async def collect(self, target: RepoTarget, ctx: CollectorContext) -> CollectorResult:
        mentions: list[Mention] = []
        seen: set[str] = set()
        rate_limited = False
        retry_after: int | None = None

        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": ctx.config.user_agent,
        }
        if ctx.config.github_token:
            headers["Authorization"] = f"Bearer {ctx.config.github_token}"

        full_name = target.full_name

        # 1. Issues & PRs mentioning the repo across OTHER repositories
        issue_q = f'"{full_name}" -repo:{full_name}'
        rl, ra = await self._search_issues(issue_q, headers, ctx, mentions, seen)
        rate_limited = rate_limited or rl
        retry_after = retry_after or ra

        # 2. Repositories / awesome-lists referencing owner/repo in description/README
        if not rate_limited:
            repo_q = f'"{full_name}" in:readme,description'
            rl, ra = await self._search_repositories(repo_q, target, headers, ctx, mentions, seen)
            rate_limited = rate_limited or rl
            retry_after = retry_after or ra

        # 3. Code search (requires GITHUB_TOKEN per GitHub API rules)
        if not rate_limited and ctx.config.github_token:
            code_q = f'"{full_name}" -repo:{full_name}'
            rl, ra = await self._search_code(code_q, headers, ctx, mentions, seen)
            rate_limited = rate_limited or rl
            retry_after = retry_after or ra

        return CollectorResult(
            mentions=mentions,
            rate_limited=rate_limited,
            retry_after_seconds=retry_after,
        )

    async def _search_issues(
        self,
        query: str,
        headers: dict[str, str],
        ctx: CollectorContext,
        mentions: list[Mention],
        seen: set[str],
    ) -> tuple[bool, int | None]:
        req_headers = dict(headers)
        cache_key = f"gh:issues:{query}"
        if ctx.store:
            etag, _ = ctx.store.get_http_validators(cache_key)
            if etag:
                req_headers["If-None-Match"] = etag

        try:
            resp = await ctx.client.get(
                "https://api.github.com/search/issues",
                params={"q": query, "sort": "created", "order": "desc", "per_page": 30},
                headers=req_headers,
                timeout=ctx.config.request_timeout,
            )
        except httpx.HTTPError:
            return False, None

        if resp.status_code == 304:
            return False, None
        if resp.status_code in (403, 429):
            ra = resp.headers.get("Retry-After")
            return True, int(ra) if ra and ra.isdigit() else 60
        if resp.status_code != 200:
            return False, None

        if ctx.store:
            ctx.store.set_http_validators(cache_key, resp.headers.get("ETag"), None)

        try:
            payload = resp.json()
        except ValueError:
            return False, None

        for item in payload.get("items", []):
            if not isinstance(item, dict):
                continue
            html_url = str(item.get("html_url") or "")
            canon = normalize_url(html_url)
            if not canon or canon in seen:
                continue
            seen.add(canon)

            body = str(item.get("body") or "")
            user = (item.get("user") or {}).get("login") or ""
            reactions = item.get("reactions") or {}
            likes = int(reactions.get("total_count") or 0) if isinstance(reactions, dict) else 0
            kind = "PR" if "pull_request" in item else "Issue"

            mentions.append(
                Mention(
                    url=html_url,
                    canonical_url=canon,
                    platform="github",
                    source_collector=self.name,
                    title=f"[GitHub {kind}] {str(item.get('title') or '').strip()}",
                    snippet=body[:400],
                    author=str(user),
                    published_at=str(item.get("created_at") or "") or None,
                    likes=likes,
                    comments=int(item.get("comments") or 0),
                    outbound_links=extract_urls_from_text(body),
                    matched_query=query,
                )
            )
        return False, None

    async def _search_repositories(
        self,
        query: str,
        target: RepoTarget,
        headers: dict[str, str],
        ctx: CollectorContext,
        mentions: list[Mention],
        seen: set[str],
    ) -> tuple[bool, int | None]:
        try:
            resp = await ctx.client.get(
                "https://api.github.com/search/repositories",
                params={"q": query, "sort": "updated", "order": "desc", "per_page": 20},
                headers=headers,
                timeout=ctx.config.request_timeout,
            )
        except httpx.HTTPError:
            return False, None

        if resp.status_code in (403, 429):
            ra = resp.headers.get("Retry-After")
            return True, int(ra) if ra and ra.isdigit() else 60
        if resp.status_code != 200:
            return False, None

        try:
            payload = resp.json()
        except ValueError:
            return False, None

        for repo in payload.get("items", []):
            if not isinstance(repo, dict):
                continue
            full = str(repo.get("full_name") or "")
            if full.lower() == target.full_name.lower():
                continue
            html_url = str(repo.get("html_url") or "")
            canon = normalize_url(html_url)
            if not canon or canon in seen:
                continue
            seen.add(canon)

            owner_login = str(((repo.get("owner") or {}).get("login")) or "")
            desc = str(repo.get("description") or "")
            mentions.append(
                Mention(
                    url=html_url,
                    canonical_url=canon,
                    platform="github",
                    source_collector=self.name,
                    title=f"[GitHub Repo] {full}",
                    snippet=f"{desc} (mentions {target.full_name})".strip()[:400],
                    author=owner_login,
                    published_at=str(repo.get("pushed_at") or repo.get("created_at") or "") or None,
                    likes=int(repo.get("stargazers_count") or 0),
                    reposts=int(repo.get("forks_count") or 0),
                    outbound_links=[target.canonical_url],
                    matched_query=query,
                )
            )
        return False, None

    async def _search_code(
        self,
        query: str,
        headers: dict[str, str],
        ctx: CollectorContext,
        mentions: list[Mention],
        seen: set[str],
    ) -> tuple[bool, int | None]:
        try:
            resp = await ctx.client.get(
                "https://api.github.com/search/code",
                params={"q": query, "per_page": 20},
                headers=headers,
                timeout=ctx.config.request_timeout,
            )
        except httpx.HTTPError:
            return False, None

        if resp.status_code in (403, 429):
            ra = resp.headers.get("Retry-After")
            return True, int(ra) if ra and ra.isdigit() else 60
        if resp.status_code != 200:
            return False, None

        try:
            payload = resp.json()
        except ValueError:
            return False, None

        for item in payload.get("items", []):
            if not isinstance(item, dict):
                continue
            html_url = str(item.get("html_url") or "")
            canon = normalize_url(html_url)
            if not canon or canon in seen:
                continue
            seen.add(canon)

            repo_info = item.get("repository") or {}
            repo_full = str(repo_info.get("full_name") or "")
            owner_login = str(((repo_info.get("owner") or {}).get("login")) or "")
            path = str(item.get("path") or "")

            mentions.append(
                Mention(
                    url=html_url,
                    canonical_url=canon,
                    platform="github",
                    source_collector=self.name,
                    title=f"[GitHub File] {repo_full}/{path}",
                    snippet=f"Reference found in {repo_full}:{path}",
                    author=owner_login,
                    published_at=None,
                    outbound_links=[f"https://github.com/{repo_full}"] if repo_full else [],
                    matched_query=query,
                )
            )
        return False, None

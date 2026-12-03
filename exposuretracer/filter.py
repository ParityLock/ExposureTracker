"""False-positive / noise filtering with context-aware confidence scoring."""

from __future__ import annotations

import re

from .models import Mention, RepoTarget
from .normalize import normalize_url

_CONFIDENCE_ORDER = {"rejected": 0, "low": 1, "medium": 2, "high": 3}

_TECH_CONTEXT_KEYWORDS = {
    "github",
    "repo",
    "repository",
    "open source",
    "open-source",
    "opensource",
    "cli",
    "tool",
    "script",
    "library",
    "package",
    "release",
    "python",
    "rust",
    "golang",
    "javascript",
    "typescript",
    "stars",
    "mit license",
    "docker",
    "api",
    "git clone",
    "pip install",
}

_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "that",
    "this",
    "your",
    "into",
    "over",
    "tool",
    "using",
    "built",
    "based",
    "open",
    "source",
    "simple",
    "fast",
    "lightweight",
    "python",
}


def _repo_keywords(target: RepoTarget) -> set[str]:
    kws: set[str] = set()
    for topic in target.topics:
        if len(topic) >= 3:
            kws.add(topic.lower())
    if target.language:
        kws.add(target.language.lower())
    for token in re.findall(r"[a-zA-Z0-9_-]{4,}", target.description.lower()):
        if token not in _STOPWORDS:
            kws.add(token)
    return kws


def _is_target_itself(mention: Mention, target: RepoTarget) -> bool:
    """Exclude the target repository's own root page / own repo tree URLs."""
    canon = normalize_url(mention.canonical_url or mention.url).lower()
    target_canon = normalize_url(target.canonical_url).lower()
    if canon == target_canon:
        return True
    # Allow external issues/PRs on OTHER repos, exclude the repo's own root subpages
    own_prefixes = (
        f"{target_canon}/tree/",
        f"{target_canon}/blob/",
        f"{target_canon}/releases",
        f"{target_canon}/commits",
        f"{target_canon}/stargazers",
        f"{target_canon}/watchers",
        f"{target_canon}/network",
        f"{target_canon}/wiki",
    )
    return canon.startswith(own_prefixes)


def score_mention_confidence(mention: Mention, target: RepoTarget) -> Mention:
    """Assign confidence ('high', 'medium', 'low', 'rejected') and reasons to a mention."""
    reasons: list[str] = []

    if _is_target_itself(mention, target):
        mention.confidence = "rejected"
        mention.confidence_reasons = ["target_self_page"]
        return mention

    owner_l = target.owner.lower()
    repo_l = target.repo.lower()
    full_l = f"{owner_l}/{repo_l}"
    gh_url_l = f"github.com/{full_l}"

    combined_text = " ".join(
        [
            mention.url or "",
            mention.title or "",
            mention.snippet or "",
            " ".join(mention.outbound_links),
            " ".join(mention.resolved_links),
        ]
    ).lower()

    all_links = [
        normalize_url(u).lower()
        for u in [mention.url, *mention.outbound_links, *mention.resolved_links]
        if u
    ]

    # 1. Direct canonical GitHub URL in links or text
    if any(gh_url_l in link for link in all_links) or gh_url_l in combined_text:
        reasons.append("direct_github_url")
        mention.confidence = "high"
        mention.confidence_reasons = reasons
        return mention

    # 2. Exact owner/repo match
    if full_l in combined_text:
        reasons.append("exact_owner_repo")
        mention.confidence = "high"
        mention.confidence_reasons = reasons
        return mention

    # 3. Dedicated homepage URL match
    if target.homepage:
        hp_clean = normalize_url(target.homepage).lower().replace("https://", "")
        if hp_clean and "github.com" not in hp_clean and hp_clean in combined_text:
            reasons.append("homepage_url_match")
            mention.confidence = "high"
            mention.confidence_reasons = reasons
            return mention

    # 4. Repo name match with contextual verification
    repo_pattern = re.compile(rf"(?<![a-z0-9]){re.escape(repo_l)}(?![a-z0-9])", re.IGNORECASE)
    if repo_pattern.search(combined_text):
        reasons.append("repo_name_match")
        context_hits = 0

        if owner_l in combined_text:
            reasons.append("owner_name_cooccurrence")
            context_hits += 2

        tech_hits = [kw for kw in _TECH_CONTEXT_KEYWORDS if kw in combined_text]
        if tech_hits:
            reasons.append(f"tech_context:{tech_hits[0]}")
            context_hits += 1

        desc_kws = _repo_keywords(target)
        desc_hits = [kw for kw in desc_kws if kw in combined_text]
        if desc_hits:
            reasons.append(f"repo_topic:{desc_hits[0]}")
            context_hits += 1

        if mention.platform in ("hackernews", "lobsters", "devto", "github"):
            reasons.append("developer_platform")
            context_hits += 1

        if context_hits >= 2:
            mention.confidence = "medium"
        elif context_hits == 1 and len(repo_l) >= 8:
            mention.confidence = "medium"
        elif context_hits == 1:
            mention.confidence = "low"
        else:
            mention.confidence = "rejected"
            reasons.append("generic_name_no_context")
    else:
        mention.confidence = "rejected"
        reasons.append("no_target_signal")

    mention.confidence_reasons = reasons
    return mention


def filter_mentions(
    mentions: list[Mention],
    target: RepoTarget,
    min_confidence: str = "medium",
) -> tuple[list[Mention], int]:
    """Score all mentions and drop anything below min_confidence."""
    threshold = _CONFIDENCE_ORDER.get(min_confidence.lower(), 2)
    kept: list[Mention] = []
    rejected = 0

    for mention in mentions:
        score_mention_confidence(mention, target)
        if _CONFIDENCE_ORDER.get(mention.confidence, 0) >= threshold:
            kept.append(mention)
        else:
            rejected += 1

    return kept, rejected

"""Core data structures for ExposureTracer."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso_datetime(value: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp string into a timezone-aware UTC datetime."""
    if not value:
        return None
    raw = value.strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@dataclass
class RepoTarget:
    """Normalized representation of the target GitHub repository."""

    owner: str
    repo: str
    canonical_url: str
    description: str = ""
    homepage: str = ""
    topics: list[str] = field(default_factory=list)
    language: str = ""
    created_at: str | None = None
    stars: int = 0
    forks: int = 0
    open_issues: int = 0
    custom_keywords: list[str] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.repo}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "owner": self.owner,
            "repo": self.repo,
            "full_name": self.full_name,
            "canonical_url": self.canonical_url,
            "description": self.description,
            "homepage": self.homepage,
            "topics": list(self.topics),
            "language": self.language,
            "created_at": self.created_at,
            "stars": self.stars,
            "forks": self.forks,
            "open_issues": self.open_issues,
            "custom_keywords": list(self.custom_keywords),
            "queries": list(self.queries),
        }


@dataclass
class Mention:
    """A single discovered mention of the target repository."""

    url: str
    canonical_url: str
    platform: str
    source_collector: str
    title: str = ""
    snippet: str = ""
    author: str = ""
    published_at: str | None = None
    discovered_at: str = field(default_factory=utc_now_iso)
    likes: int = 0
    comments: int = 0
    reposts: int = 0
    views: int = 0
    author_reach: int = 0
    outbound_links: list[str] = field(default_factory=list)
    resolved_links: list[str] = field(default_factory=list)
    matched_query: str = ""
    confidence: str = "medium"  # high | medium | low | rejected
    confidence_reasons: list[str] = field(default_factory=list)
    exposure_score: float = 0.0
    cluster_id: str | None = None
    is_patient_zero: bool = False
    is_author_self_post: bool = False
    duplicate_urls: list[str] = field(default_factory=list)
    collectors_seen: list[str] = field(default_factory=list)
    raw_meta: dict[str, Any] = field(default_factory=dict)

    @property
    def mention_id(self) -> str:
        return self.canonical_url

    @property
    def engagement_total(self) -> int:
        return int(self.likes) + int(self.comments) + int(self.reposts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.mention_id,
            "url": self.url,
            "canonical_url": self.canonical_url,
            "platform": self.platform,
            "source_collector": self.source_collector,
            "collectors_seen": list(self.collectors_seen or [self.source_collector]),
            "title": self.title,
            "snippet": self.snippet,
            "author": self.author,
            "published_at": self.published_at,
            "discovered_at": self.discovered_at,
            "likes": self.likes,
            "comments": self.comments,
            "reposts": self.reposts,
            "views": self.views,
            "author_reach": self.author_reach,
            "outbound_links": list(self.outbound_links),
            "resolved_links": list(self.resolved_links),
            "matched_query": self.matched_query,
            "confidence": self.confidence,
            "confidence_reasons": list(self.confidence_reasons),
            "exposure_score": round(self.exposure_score, 2),
            "cluster_id": self.cluster_id,
            "is_patient_zero": self.is_patient_zero,
            "is_author_self_post": self.is_author_self_post,
            "duplicate_urls": list(self.duplicate_urls),
        }


@dataclass
class MentionCluster:
    """Group of near-duplicate or cross-posted mentions."""

    cluster_id: str
    canonical_mention_id: str
    member_ids: list[str]
    platforms: list[str]
    similarity_avg: float
    representative_title: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "cluster_id": self.cluster_id,
            "canonical_mention_id": self.canonical_mention_id,
            "member_ids": list(self.member_ids),
            "size": len(self.member_ids),
            "platforms": list(self.platforms),
            "similarity_avg": round(self.similarity_avg, 3),
            "representative_title": self.representative_title,
        }


@dataclass
class RepostEdge:
    """Directed edge in the exposure propagation graph."""

    source_id: str
    target_id: str
    relation: str  # direct_citation | crosspost | text_echo | probable_cascade
    confidence: float
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source_id,
            "target": self.target_id,
            "relation": self.relation,
            "confidence": round(self.confidence, 3),
            "reason": self.reason,
        }


@dataclass
class TrafficSourceEstimate:
    """Estimated share of exposure/traffic driven by a platform."""

    platform: str
    mention_count: int
    total_exposure: float
    share_percent: float
    top_mention_url: str = ""
    github_referrer_views: int = 0
    github_referrer_uniques: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "mention_count": self.mention_count,
            "total_exposure": round(self.total_exposure, 2),
            "share_percent": round(self.share_percent, 1),
            "top_mention_url": self.top_mention_url,
            "github_referrer_views": self.github_referrer_views,
            "github_referrer_uniques": self.github_referrer_uniques,
        }


@dataclass
class StarSpike:
    """A detected burst in GitHub star velocity correlated with mentions."""

    date: str
    stars_gained: int
    baseline_avg: float
    z_score: float
    correlated_mention_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "date": self.date,
            "stars_gained": self.stars_gained,
            "baseline_avg": round(self.baseline_avg, 2),
            "z_score": round(self.z_score, 2),
            "correlated_mention_ids": list(self.correlated_mention_ids),
        }


@dataclass
class IndexCheckResult:
    """Search-engine indexation check result for the target GitHub repository URL."""

    engine: str
    label: str
    status: str  # indexed | not_indexed | unknown
    duration_ms: int = 0
    matched_url: str = ""
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "label": self.label,
            "status": self.status,
            "duration_ms": self.duration_ms,
            "matched_url": self.matched_url,
            "detail": self.detail,
        }


@dataclass
class CollectorStatus:
    """Execution status and diagnostics for one collector."""

    name: str
    ok: bool
    found: int = 0
    duration_ms: int = 0
    error: str = ""
    rate_limited: bool = False
    skipped: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "ok": self.ok,
            "found": self.found,
            "duration_ms": self.duration_ms,
            "error": self.error,
            "rate_limited": self.rate_limited,
            "skipped": self.skipped,
        }


@dataclass
class ScanDiff:
    """Differences relative to the previous stored scan."""

    previous_scan_at: str | None = None
    new_mention_ids: list[str] = field(default_factory=list)
    updated_mention_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "previous_scan_at": self.previous_scan_at,
            "new_count": len(self.new_mention_ids),
            "updated_count": len(self.updated_mention_ids),
            "new_mention_ids": list(self.new_mention_ids),
            "updated_mention_ids": list(self.updated_mention_ids),
        }


@dataclass
class ScanReport:
    """Complete ExposureTracer output report."""

    target: RepoTarget
    scanned_at: str
    mentions: list[Mention] = field(default_factory=list)
    rejected_count: int = 0
    patient_zero: Mention | None = None
    organic_patient_zero: Mention | None = None
    clusters: list[MentionCluster] = field(default_factory=list)
    edges: list[RepostEdge] = field(default_factory=list)
    traffic_sources: list[TrafficSourceEstimate] = field(default_factory=list)
    star_history: dict[str, int] = field(default_factory=dict)
    star_spikes: list[StarSpike] = field(default_factory=list)
    github_referrers: list[dict[str, Any]] = field(default_factory=list)
    indexation: list[IndexCheckResult] = field(default_factory=list)
    collector_statuses: list[CollectorStatus] = field(default_factory=list)
    diff: ScanDiff = field(default_factory=ScanDiff)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": "ExposureTracer",
            "scanned_at": self.scanned_at,
            "target": self.target.to_dict(),
            "summary": {
                "total_mentions": len(self.mentions),
                "rejected_noise": self.rejected_count,
                "platforms_count": len({m.platform for m in self.mentions}),
                "clusters_count": len(self.clusters),
                "repost_edges_count": len(self.edges),
                "total_exposure_score": round(sum(m.exposure_score for m in self.mentions), 2),
                "indexed_engines": [i.engine for i in self.indexation if i.status == "indexed"],
                "patient_zero_url": self.patient_zero.canonical_url if self.patient_zero else None,
                "organic_patient_zero_url": (
                    self.organic_patient_zero.canonical_url if self.organic_patient_zero else None
                ),
            },
            "indexation": [i.to_dict() for i in self.indexation],
            "patient_zero": self.patient_zero.to_dict() if self.patient_zero else None,
            "organic_patient_zero": (
                self.organic_patient_zero.to_dict() if self.organic_patient_zero else None
            ),
            "traffic_sources": [t.to_dict() for t in self.traffic_sources],
            "star_history": dict(self.star_history),
            "star_spikes": [s.to_dict() for s in self.star_spikes],
            "github_referrers": list(self.github_referrers),
            "clusters": [c.to_dict() for c in self.clusters],
            "repost_chains": [e.to_dict() for e in self.edges],
            "mentions": [m.to_dict() for m in self.mentions],
            "collectors": [c.to_dict() for c in self.collector_statuses],
            "diff": self.diff.to_dict(),
        }

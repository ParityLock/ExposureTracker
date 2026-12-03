"""Repost chain & propagation DAG builder."""

from __future__ import annotations

import re
from datetime import datetime

from .models import Mention, MentionCluster, RepostEdge, parse_iso_datetime
from .normalize import normalize_url


def _norm_author(author: str) -> str:
    cleaned = (author or "").strip().lower()
    cleaned = re.sub(r"^(u/|@)", "", cleaned)
    cleaned = re.sub(r"[^a-z0-9_.-]", "", cleaned)
    return cleaned


def _get_dt(m: Mention) -> datetime | None:
    return parse_iso_datetime(m.published_at)


def build_repost_chains(
    mentions: list[Mention],
    clusters: list[MentionCluster],
    patient_zero: Mention | None = None,
) -> list[RepostEdge]:
    """Infer directed propagation edges (parent -> child) between mentions."""
    if len(mentions) < 2:
        return []

    by_id = {m.mention_id: m for m in mentions}
    edges: list[RepostEdge] = []
    seen_pairs: set[tuple[str, str]] = set()
    has_parent: set[str] = set()

    def add_edge(src: str, dst: str, relation: str, confidence: float, reason: str) -> None:
        if src == dst or (src, dst) in seen_pairs or (dst, src) in seen_pairs:
            return
        seen_pairs.add((src, dst))
        has_parent.add(dst)
        edges.append(
            RepostEdge(
                source_id=src,
                target_id=dst,
                relation=relation,
                confidence=confidence,
                reason=reason,
            )
        )

    # 1. Direct citation / backlink: mention B explicitly links to mention A's canonical URL
    for child in mentions:
        candidate_links = {
            normalize_url(u)
            for u in (*child.outbound_links, *child.resolved_links)
            if u
        }
        for link in candidate_links:
            parent = by_id.get(link)
            if parent and parent.mention_id != child.mention_id:
                add_edge(
                    parent.mention_id,
                    child.mention_id,
                    relation="direct_citation",
                    confidence=0.95,
                    reason=f"Directly links to {parent.platform} post",
                )

    # 2. Same author cross-posting across platforms in chronological order
    by_author: dict[str, list[Mention]] = {}
    for m in mentions:
        na = _norm_author(m.author)
        if len(na) >= 3:
            by_author.setdefault(na, []).append(m)

    for author_key, posts in by_author.items():
        if len(posts) < 2:
            continue
        dated = sorted(
            posts,
            key=lambda x: (_get_dt(x) is None, (_get_dt(x).timestamp() if _get_dt(x) else float("inf"))),
        )
        root = dated[0]
        root_dt = _get_dt(root)
        for nxt in dated[1:]:
            if nxt.mention_id in has_parent:
                continue
            nxt_dt = _get_dt(nxt)
            if root_dt and nxt_dt:
                delta_h = (nxt_dt - root_dt).total_seconds() / 3600.0
                if delta_h < 0 or delta_h > 24 * 14:
                    continue
            if root.platform != nxt.platform:
                add_edge(
                    root.mention_id,
                    nxt.mention_id,
                    relation="crosspost",
                    confidence=0.85,
                    reason=f"Same author ({author_key}) cross-posted from {root.platform} to {nxt.platform}",
                )

    # 3. Text similarity cluster echo (origin -> subsequent near-duplicate reposts)
    for cluster in clusters:
        origin = by_id.get(cluster.canonical_mention_id)
        if not origin:
            continue
        for member_id in cluster.member_ids:
            if member_id == origin.mention_id or member_id in has_parent:
                continue
            add_edge(
                origin.mention_id,
                member_id,
                relation="text_echo",
                confidence=min(0.85, max(0.55, cluster.similarity_avg)),
                reason=f"Near-duplicate text in {cluster.cluster_id} (sim {cluster.similarity_avg:.2f})",
            )

    # 4. Probable temporal cascade from Patient Zero / high-impact hub for unlinked posts within 72h
    dated_mentions = [m for m in mentions if _get_dt(m) is not None]
    dated_mentions.sort(key=lambda m: _get_dt(m).timestamp())  # type: ignore[union-attr]

    if dated_mentions:
        seed = patient_zero or dated_mentions[0]
        seed_dt = _get_dt(seed)
        # Identify major hubs (seed + top exposure posts)
        hubs = [seed]
        for cand in sorted(mentions, key=lambda x: x.exposure_score, reverse=True)[:4]:
            if cand.mention_id != seed.mention_id and _get_dt(cand) is not None and cand.exposure_score >= 15.0:
                hubs.append(cand)

        for child in dated_mentions:
            if child.mention_id == seed.mention_id or child.mention_id in has_parent:
                continue
            child_dt = _get_dt(child)
            assert child_dt is not None

            best_hub: Mention | None = None
            best_score = -1.0
            for hub in hubs:
                hub_dt = _get_dt(hub)
                if not hub_dt or hub.mention_id == child.mention_id:
                    continue
                delta_h = (child_dt - hub_dt).total_seconds() / 3600.0
                if 0.05 <= delta_h <= 72.0:
                    weight = (hub.exposure_score + 10.0) / (1.0 + delta_h / 6.0)
                    if weight > best_score:
                        best_score = weight
                        best_hub = hub

            if best_hub is not None:
                best_dt = _get_dt(best_hub)
                delta_h = (child_dt - best_dt).total_seconds() / 3600.0  # type: ignore[operator]
                add_edge(
                    best_hub.mention_id,
                    child.mention_id,
                    relation="probable_cascade",
                    confidence=0.45,
                    reason=f"Appeared {delta_h:.1f}h after {best_hub.platform} hub",
                )
            elif seed_dt is not None:
                delta_h = (child_dt - seed_dt).total_seconds() / 3600.0
                if 0.0 < delta_h <= 168.0:
                    add_edge(
                        seed.mention_id,
                        child.mention_id,
                        relation="probable_cascade",
                        confidence=0.35,
                        reason=f"Appeared {delta_h:.1f}h after Patient Zero",
                    )

    return edges

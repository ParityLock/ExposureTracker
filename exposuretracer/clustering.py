"""Pure-Python text-similarity duplicate & cross-post clustering (TF-IDF cosine + shingle Jaccard)."""

from __future__ import annotations

import math
import re
from collections import Counter

from .models import Mention, MentionCluster, parse_iso_datetime

_TOKEN_RE = re.compile(r"[a-zA-Z0-9\u0400-\u04FF]{2,}")
_URL_STRIP_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "your", "have", "are",
    "was", "were", "will", "just", "check", "out", "new", "tool", "github",
    "http", "https", "com", "www", "open", "source", "project", "repo",
}


def _tokenize(text: str) -> list[str]:
    cleaned = _URL_STRIP_RE.sub(" ", text or "").lower()
    return [tok for tok in _TOKEN_RE.findall(cleaned) if tok not in _STOPWORDS]


def _shingles(tokens: list[str], k: int = 3) -> set[tuple[str, ...]]:
    if len(tokens) < k:
        return {tuple(tokens)} if tokens else set()
    return {tuple(tokens[i : i + k]) for i in range(len(tokens) - k + 1)}


def _build_tfidf_vectors(docs_tokens: list[list[str]]) -> list[dict[str, float]]:
    n_docs = len(docs_tokens)
    if n_docs == 0:
        return []
    df: Counter[str] = Counter()
    for tokens in docs_tokens:
        for tok in set(tokens):
            df[tok] += 1

    vectors: list[dict[str, float]] = []
    for tokens in docs_tokens:
        if not tokens:
            vectors.append({})
            continue
        tf = Counter(tokens)
        total = float(len(tokens))
        vec: dict[str, float] = {}
        for tok, cnt in tf.items():
            idf = math.log((n_docs + 1.0) / (df[tok] + 1.0)) + 1.0
            vec[tok] = (cnt / total) * idf
        vectors.append(vec)
    return vectors


def _cosine_sim(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    dot = sum(val * b.get(k, 0.0) for k, val in a.items())
    if dot <= 0.0:
        return 0.0
    norm_a = math.sqrt(sum(v * v for v in a.values()))
    norm_b = math.sqrt(sum(v * v for v in b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _jaccard_sim(a: set[tuple[str, ...]], b: set[tuple[str, ...]]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter == 0:
        return 0.0
    return inter / float(len(a | b))


def _sort_key_earliest(m: Mention) -> tuple[int, float, int]:
    dt = parse_iso_datetime(m.published_at)
    if dt is not None:
        return (0, dt.timestamp(), -m.engagement_total)
    return (1, float("inf"), -m.engagement_total)


def cluster_similar_mentions(
    mentions: list[Mention],
    similarity_threshold: float = 0.56,
) -> list[MentionCluster]:
    """Group cross-posts and near-duplicate mentions across platforms using hybrid text similarity."""
    n = len(mentions)
    if n < 2:
        return []

    texts = [f"{m.title} {m.snippet}".strip() for m in mentions]
    tokens_list = [_tokenize(t) for t in texts]
    vectors = _build_tfidf_vectors(tokens_list)
    shingle_sets = [_shingles(toks, k=3) for toks in tokens_list]

    # Union-Find for transitive near-duplicate grouping
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    pair_sims: dict[tuple[int, int], float] = {}
    for i in range(n):
        if len(tokens_list[i]) < 3:
            continue
        for j in range(i + 1, n):
            if len(tokens_list[j]) < 3:
                continue
            cos = _cosine_sim(vectors[i], vectors[j])
            jac = _jaccard_sim(shingle_sets[i], shingle_sets[j])
            combined = 0.72 * cos + 0.28 * jac
            if combined >= similarity_threshold or cos >= 0.72 or jac >= 0.5:
                union(i, j)
                pair_sims[(i, j)] = combined

    groups: dict[int, list[int]] = {}
    for idx in range(n):
        root = find(idx)
        groups.setdefault(root, []).append(idx)

    clusters: list[MentionCluster] = []
    cluster_num = 1
    for indices in groups.values():
        if len(indices) < 2:
            continue

        members = [mentions[i] for i in indices]
        members.sort(key=_sort_key_earliest)
        cid = f"cluster-{cluster_num}"
        cluster_num += 1

        for m in members:
            m.cluster_id = cid

        sims = [
            pair_sims[(min(a, b), max(a, b))]
            for idx_pos, a in enumerate(indices)
            for b in indices[idx_pos + 1 :]
            if (min(a, b), max(a, b)) in pair_sims
        ]
        avg_sim = sum(sims) / len(sims) if sims else similarity_threshold

        clusters.append(
            MentionCluster(
                cluster_id=cid,
                canonical_mention_id=members[0].mention_id,
                member_ids=[m.mention_id for m in members],
                platforms=sorted({m.platform for m in members}),
                similarity_avg=avg_sim,
                representative_title=members[0].title,
            )
        )

    clusters.sort(key=lambda c: (-len(c.member_ids), c.cluster_id))
    return clusters

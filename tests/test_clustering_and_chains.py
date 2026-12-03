"""Tests for text-similarity clustering, Patient Zero, and repost chain inference."""

from __future__ import annotations

import unittest

from exposuretracer.analysis import calculate_exposure_score, identify_patient_zero
from exposuretracer.chains import build_repost_chains
from exposuretracer.clustering import cluster_similar_mentions
from exposuretracer.models import Mention, RepoTarget


class TestClusteringAndChains(unittest.TestCase):
    def setUp(self) -> None:
        self.target = RepoTarget(
            owner="ParityLock",
            repo="VoidBox",
            canonical_url="https://github.com/ParityLock/VoidBox",
        )

    def test_text_similarity_clustering(self) -> None:
        m1 = Mention(
            url="https://reddit.com/r/netsec/comments/1",
            canonical_url="https://reddit.com/r/netsec/comments/1",
            platform="reddit",
            source_collector="reddit",
            title="VoidBox is a local malware analysis sandbox for Windows Sandbox with YARA and PCAP",
            snippet="Detonate suspicious scripts locally without uploading samples to cloud sandboxes.",
            published_at="2026-06-01T10:00:00Z",
        )
        m2 = Mention(
            url="https://x.com/secnews/status/99",
            canonical_url="https://x.com/secnews/status/99",
            platform="x",
            source_collector="dorks",
            title="VoidBox local malware analysis sandbox for Windows Sandbox with YARA and PCAP",
            snippet="Detonate suspicious scripts locally without uploading samples to cloud sandboxes!",
            published_at="2026-06-01T14:00:00Z",
        )
        m3 = Mention(
            url="https://news.ycombinator.com/item?id=555",
            canonical_url="https://news.ycombinator.com/item?id=555",
            platform="hackernews",
            source_collector="hackernews",
            title="Discussion on kernel drivers vs user-mode telemetry hooks",
            snippet="Comparing ETW providers and Job Objects on Windows 11.",
            published_at="2026-06-02T09:00:00Z",
        )

        clusters = cluster_similar_mentions([m1, m2, m3])
        self.assertEqual(len(clusters), 1)
        self.assertEqual(clusters[0].canonical_mention_id, m1.canonical_url)
        self.assertEqual(set(clusters[0].member_ids), {m1.canonical_url, m2.canonical_url})
        self.assertIsNone(m3.cluster_id)

    def test_patient_zero_and_repost_chains(self) -> None:
        # Author self-post first
        self_post = Mention(
            url="https://reddit.com/r/cybersecurity/comments/a1",
            canonical_url="https://reddit.com/r/cybersecurity/comments/a1",
            platform="reddit",
            source_collector="reddit",
            title="I built VoidBox for Windows Sandbox triage",
            author="u/ParityLock",
            published_at="2026-06-01T08:00:00Z",
            likes=50,
            confidence="high",
            confidence_reasons=["direct_github_url"],
        )
        # Same author cross-post to Dev.to
        crosspost = Mention(
            url="https://dev.to/paritylock/voidbox-intro",
            canonical_url="https://dev.to/paritylock/voidbox-intro",
            platform="devto",
            source_collector="devto",
            title="Introducing VoidBox",
            author="@ParityLock",
            published_at="2026-06-01T11:00:00Z",
            likes=20,
            confidence="high",
            confidence_reasons=["direct_github_url"],
        )
        # External user citing the Reddit thread directly
        cited = Mention(
            url="https://bsky.app/profile/infosec/post/xyz",
            canonical_url="https://bsky.app/profile/infosec/post/xyz",
            platform="bluesky",
            source_collector="bluesky",
            title="Saw this neat thread on Reddit about VoidBox",
            author="@infosec",
            published_at="2026-06-01T13:00:00Z",
            outbound_links=["https://reddit.com/r/cybersecurity/comments/a1"],
            likes=35,
            confidence="high",
            confidence_reasons=["direct_github_url"],
        )

        mentions = [self_post, crosspost, cited]
        for m in mentions:
            m.exposure_score = calculate_exposure_score(m, self.target)

        pz, organic = identify_patient_zero(mentions, self.target)
        self.assertEqual(pz.canonical_url, self_post.canonical_url)
        self.assertTrue(pz.is_author_self_post)
        self.assertEqual(organic.canonical_url, cited.canonical_url)

        edges = build_repost_chains(mentions, [], patient_zero=pz)
        rel_map = {(e.source_id, e.target_id): e.relation for e in edges}
        self.assertEqual(rel_map[(self_post.canonical_url, cited.canonical_url)], "direct_citation")
        self.assertEqual(rel_map[(self_post.canonical_url, crosspost.canonical_url)], "crosspost")


if __name__ == "__main__":
    unittest.main()

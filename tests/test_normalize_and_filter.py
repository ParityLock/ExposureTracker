"""Tests for target parsing, URL normalization, deduplication, noise filtering, and unshortening."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

import httpx

from exposuretracer.config import TracerConfig
from exposuretracer.filter import filter_mentions
from exposuretracer.models import Mention, RepoTarget
from exposuretracer.normalize import (
    deduplicate_mentions,
    detect_platform,
    extract_author_from_url,
    normalize_url,
)
from exposuretracer.storage import ExposureStore
from exposuretracer.target import parse_repo_input
from exposuretracer.unshortener import is_shortened_url, resolve_short_url, unshorten_mention_links


class TestTargetAndNormalize(unittest.TestCase):
    def test_parse_repo_formats(self) -> None:
        t1 = parse_repo_input("ParityLock/VoidBox")
        t2 = parse_repo_input("https://github.com/ParityLock/VoidBox.git")
        t3 = parse_repo_input("github.com/ParityLock/VoidBox/tree/main")
        for t in (t1, t2, t3):
            self.assertEqual(t.owner, "ParityLock")
            self.assertEqual(t.repo, "VoidBox")
            self.assertEqual(t.canonical_url, "https://github.com/ParityLock/VoidBox")
            self.assertIn("github.com/ParityLock/VoidBox", t.queries)

        with self.assertRaises(ValueError):
            parse_repo_input("https://gitlab.com/foo/bar")
        with self.assertRaises(ValueError):
            parse_repo_input("not-a-repo")

    def test_normalize_url_and_platform(self) -> None:
        self.assertEqual(
            normalize_url("https://mobile.twitter.com/alice/status/12345?s=20&t=abc&utm_source=x"),
            "https://x.com/alice/status/12345",
        )
        self.assertEqual(
            normalize_url("https://old.reddit.com/r/netsec/comments/abc123/cool_sandbox/?utm_medium=web"),
            "https://reddit.com/r/netsec/comments/abc123",
        )
        self.assertEqual(
            normalize_url("https://t.me/s/cyber_channel/42"),
            "https://t.me/cyber_channel/42",
        )
        self.assertEqual(
            normalize_url("https://youtu.be/dQw4w9WgXcQ?si=xyz"),
            "https://youtube.com/watch?v=dQw4w9WgXcQ",
        )
        self.assertEqual(detect_platform("https://news.ycombinator.com/item?id=1"), "hackernews")
        self.assertEqual(detect_platform("https://www.linkedin.com/posts/alice_cool-tool"), "linkedin")
        self.assertEqual(extract_author_from_url("https://x.com/alice/status/99", "x"), "@alice")

    def test_deduplicate_merges_best_metadata(self) -> None:
        m1 = Mention(
            url="https://twitter.com/alice/status/10?s=20",
            canonical_url="",
            platform="x",
            source_collector="dorks:ddg",
            title="Short",
            published_at="2026-05-02T12:00:00Z",
            likes=5,
        )
        m2 = Mention(
            url="https://x.com/alice/status/10",
            canonical_url="",
            platform="x",
            source_collector="dorks:brave",
            title="Much longer and richer title about VoidBox",
            published_at="2026-05-02T10:00:00Z",
            likes=42,
            reposts=7,
        )
        merged = deduplicate_mentions([m1, m2])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].published_at, "2026-05-02T10:00:00Z")
        self.assertEqual(merged[0].likes, 42)
        self.assertEqual(merged[0].reposts, 7)
        self.assertIn("dorks:brave", merged[0].collectors_seen)
        self.assertIn("dorks:ddg", merged[0].collectors_seen)


class TestFalsePositiveFilter(unittest.TestCase):
    def test_confidence_levels_and_noise_rejection(self) -> None:
        target = RepoTarget(
            owner="ParityLock",
            repo="Uptime",
            canonical_url="https://github.com/ParityLock/Uptime",
            description="Windows kernel uptime watchdog utility",
            topics=["windows", "uptime"],
            language="Python",
        )

        # Direct GitHub URL -> high
        m_direct = Mention(
            url="https://news.ycombinator.com/item?id=100",
            canonical_url="https://news.ycombinator.com/item?id=100",
            platform="hackernews",
            source_collector="hackernews",
            title="Show HN: Cool tool",
            outbound_links=["https://github.com/ParityLock/Uptime"],
        )
        # Generic word 'uptime' with zero tech/owner context -> rejected
        m_noise = Mention(
            url="https://example.com/blog/coffee-uptime",
            canonical_url="https://example.com/blog/coffee-uptime",
            platform="web",
            source_collector="dorks",
            title="My morning uptime routine",
            snippet="Drinking espresso keeps my daily uptime high.",
        )
        # Repo's own GitHub page -> rejected
        m_self = Mention(
            url="https://github.com/ParityLock/Uptime",
            canonical_url="https://github.com/ParityLock/Uptime",
            platform="github",
            source_collector="dorks",
            title="ParityLock/Uptime",
        )
        # Name + owner + tech context -> medium
        m_ctx = Mention(
            url="https://dev.to/bob/review-uptime",
            canonical_url="https://dev.to/bob/review-uptime",
            platform="devto",
            source_collector="devto",
            title="Checking out Uptime by ParityLock",
            snippet="Nice open source Windows python watchdog tool.",
        )

        kept, rejected = filter_mentions([m_direct, m_noise, m_self, m_ctx], target, min_confidence="medium")
        self.assertEqual(rejected, 2)
        self.assertEqual(len(kept), 2)
        by_url = {m.canonical_url: m for m in kept}
        self.assertEqual(by_url[m_direct.canonical_url].confidence, "high")
        self.assertEqual(by_url[m_ctx.canonical_url].confidence, "medium")


class TestUnshortener(unittest.TestCase):
    def test_unshorten_redirects_and_caches(self) -> None:
        self.assertTrue(is_shortened_url("https://t.co/abc123"))
        self.assertTrue(is_shortened_url("https://lnkd.in/xyz"))
        self.assertFalse(is_shortened_url("https://github.com/ParityLock/VoidBox"))

        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            if str(request.url) == "https://t.co/abc123":
                return httpx.Response(301, headers={"Location": "https://bit.ly/step2"})
            if str(request.url) == "https://bit.ly/step2":
                return httpx.Response(
                    302,
                    headers={"Location": "https://github.com/ParityLock/VoidBox"},
                )
            return httpx.Response(200)

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                store = ExposureStore(Path(tmp) / "test.db")
                cfg = TracerConfig(unshorten_urls=True)
                transport = httpx.MockTransport(handler)
                async with httpx.AsyncClient(transport=transport) as client:
                    resolved = await resolve_short_url("https://t.co/abc123", client, cfg, store)
                    self.assertEqual(resolved, "https://github.com/ParityLock/VoidBox")
                    # Second lookup hits SQLite cache (no extra network calls)
                    before = calls["count"]
                    cached = await resolve_short_url("https://t.co/abc123", client, cfg, store)
                    self.assertEqual(cached, "https://github.com/ParityLock/VoidBox")
                    self.assertEqual(calls["count"], before)

                    m = Mention(
                        url="https://x.com/user/status/1",
                        canonical_url="https://x.com/user/status/1",
                        platform="x",
                        source_collector="dorks",
                        snippet="Check this sandbox out https://t.co/abc123",
                    )
                    await unshorten_mention_links([m], client, cfg, store)
                    self.assertIn("https://github.com/ParityLock/VoidBox", m.resolved_links)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()

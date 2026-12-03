"""End-to-end mocked tests for collectors, plugin registry, parsers, and ScanEngine."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

import httpx

from exposuretracer.collectors.feeds import parse_feed_xml
from exposuretracer.collectors.registry import build_default_registry
from exposuretracer.collectors.telegram import parse_compact_count, parse_telegram_embed_html
from exposuretracer.config import TracerConfig
from exposuretracer.engine import ScanEngine
from exposuretracer.storage import ExposureStore


class TestCollectorsAndEngine(unittest.TestCase):
    def test_telegram_and_rss_parsers(self) -> None:
        self.assertEqual(parse_compact_count("1.5K"), 1500)
        self.assertEqual(parse_compact_count("2.3M"), 2300000)

        tg_html = """
        <div class="tgme_widget_message_owner_name">CyberDigest</div>
        <div class="tgme_widget_message_text">Fresh sandbox tool: https://github.com/ParityLock/VoidBox</div>
        <span class="tgme_widget_message_views">4.2K</span>
        <time datetime="2026-06-03T15:30:00+00:00"></time>
        """
        parsed_tg = parse_telegram_embed_html(tg_html)
        self.assertEqual(parsed_tg["views"], 4200)
        self.assertEqual(parsed_tg["published_at"], "2026-06-03T15:30:00+00:00")
        self.assertIn("https://github.com/ParityLock/VoidBox", parsed_tg["links"])

        rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel><title>TechFeed</title>
          <item>
            <title>VoidBox Release</title>
            <link>https://blog.example.com/voidbox</link>
            <description>Check github.com/ParityLock/VoidBox</description>
            <pubDate>Wed, 03 Jun 2026 12:00:00 GMT</pubDate>
          </item>
        </channel></rss>
        """
        items = parse_feed_xml(rss_xml)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "VoidBox Release")
        self.assertEqual(items[0]["published_at"], "2026-06-03T12:00:00Z")

    def test_plugin_loader(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plugin_file = Path(tmp) / "custom_col.py"
            plugin_file.write_text(
                "from exposuretracer.collectors.base import BaseCollector, CollectorResult\n"
                "class CustomDemoCollector(BaseCollector):\n"
                "    name = 'custom_demo'\n"
                "    label = 'Custom Demo'\n"
                "    async def collect(self, target, ctx):\n"
                "        return CollectorResult()\n",
                encoding="utf-8",
            )
            reg = build_default_registry(plugin_dir=tmp)
            self.assertIn("custom_demo", reg.names())

    def test_full_scan_engine_with_mock_transport(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url == "https://api.github.com/repos/ParityLock/VoidBox":
                return httpx.Response(
                    200,
                    json={
                        "name": "VoidBox",
                        "owner": {"login": "ParityLock"},
                        "description": "Windows Sandbox malware analyzer",
                        "language": "Python",
                        "stargazers_count": 140,
                        "forks_count": 12,
                        "topics": ["sandbox", "malware"],
                    },
                )
            if "api.github.com/repos/ParityLock/VoidBox/stargazers" in url:
                return httpx.Response(
                    200,
                    json=[
                        {"starred_at": "2026-06-01T10:00:00Z"},
                        {"starred_at": "2026-06-02T10:00:00Z"},
                        {"starred_at": "2026-06-03T10:00:00Z"},
                        {"starred_at": "2026-06-03T11:00:00Z"},
                        {"starred_at": "2026-06-03T12:00:00Z"},
                        {"starred_at": "2026-06-03T13:00:00Z"},
                        {"starred_at": "2026-06-03T14:00:00Z"},
                        {"starred_at": "2026-06-03T15:00:00Z"},
                    ],
                )
            if "hn.algolia.com" in url:
                return httpx.Response(
                    200,
                    json={
                        "hits": [
                            {
                                "objectID": "401001",
                                "title": "Show HN: VoidBox - Local Windows Sandbox Analyzer",
                                "url": "https://github.com/ParityLock/VoidBox",
                                "author": "dima_sec",
                                "points": 95,
                                "num_comments": 31,
                                "created_at_i": 1780473600,  # 2026-06-03T08:00:00Z
                                "_tags": ["story"],
                            }
                        ]
                    },
                )
            if "www.reddit.com/search.json" in url:
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "children": [
                                {
                                    "data": {
                                        "permalink": "/r/netsec/comments/xyz9/voidbox/",
                                        "subreddit": "netsec",
                                        "title": "VoidBox local Windows Sandbox malware triage",
                                        "selftext": "Links to https://github.com/ParityLock/VoidBox",
                                        "author": "ParityLock",
                                        "created_utc": 1780387200,  # 2026-06-02T08:00:00Z
                                        "ups": 64,
                                        "num_comments": 14,
                                    }
                                }
                            ]
                        }
                    },
                )
            if "public.api.bsky.app" in url:
                return httpx.Response(
                    200,
                    json={
                        "posts": [
                            {
                                "uri": "at://did:plc:abc/app.bsky.feed.post/777",
                                "author": {"handle": "researcher.bsky.social"},
                                "record": {
                                    "text": "Great HN thread on ParityLock/VoidBox https://news.ycombinator.com/item?id=401001",
                                    "createdAt": "2026-06-03T12:00:00Z",
                                },
                                "likeCount": 22,
                                "replyCount": 3,
                                "repostCount": 6,
                            }
                        ]
                    },
                )
            if "html.duckduckgo.com" in url:
                html_doc = (
                    '<a class="result__a" href="https://x.com/infosec_bot/status/888">'
                    'New GitHub tool ParityLock/VoidBox</a>'
                    '<a class="result__snippet">Check github.com/ParityLock/VoidBox on Windows Sandbox</a>'
                )
                return httpx.Response(200, text=html_doc)
            return httpx.Response(200, json={})

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                cfg = TracerConfig(
                    db_path=str(Path(tmp) / "engine.db"),
                    unshorten_urls=False,
                    rss_feeds=[],
                )
                store = ExposureStore(cfg.db_path)
                engine = ScanEngine(cfg, store=store)
                transport = httpx.MockTransport(handler)
                async with httpx.AsyncClient(transport=transport) as client:
                    report = await engine.scan(
                        "https://github.com/ParityLock/VoidBox",
                        include_sources=["hackernews", "reddit", "bluesky", "dorks"],
                        client=client,
                    )

                self.assertEqual(report.target.full_name, "ParityLock/VoidBox")
                self.assertEqual(report.target.stars, 140)
                self.assertEqual(len(report.mentions), 4)
                platforms = {m.platform for m in report.mentions}
                self.assertEqual(platforms, {"hackernews", "reddit", "bluesky", "x"})

                # Patient Zero should be the June 2 Reddit post; Organic P0 should be June 3 HN
                self.assertIsNotNone(report.patient_zero)
                self.assertEqual(report.patient_zero.platform, "reddit")
                self.assertTrue(report.patient_zero.is_author_self_post)
                self.assertIsNotNone(report.organic_patient_zero)
                self.assertEqual(report.organic_patient_zero.platform, "hackernews")

                # Bluesky post explicitly linked the HN thread -> direct_citation edge
                direct_edges = [e for e in report.edges if e.relation == "direct_citation"]
                self.assertEqual(len(direct_edges), 1)
                self.assertIn("401001", direct_edges[0].source_id)

                # JSON serialization roundtrip sanity check
                serialized = json.dumps(report.to_dict())
                self.assertIn("ParityLock/VoidBox", serialized)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()

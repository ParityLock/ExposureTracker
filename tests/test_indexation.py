"""Tests for pre-scan search-engine indexation checker and GUI IndexationStrip."""

from __future__ import annotations

import asyncio
import base64
import os
import unittest

import httpx

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication

from exposuretracer.config import TracerConfig
from exposuretracer.gui.index_strip import IndexationStrip
from exposuretracer.indexation import (
    _find_matching_href,
    _matches_target_repo_url,
    check_repo_indexation,
    decode_bing_redirect,
)
from exposuretracer.models import IndexCheckResult, RepoTarget


class TestSearchIndexation(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.target = RepoTarget(
            owner="ParityLock",
            repo="VoidBox",
            canonical_url="https://github.com/ParityLock/VoidBox",
        )

    def test_matches_repo_url_and_ignores_query_echo(self) -> None:
        self.assertTrue(_matches_target_repo_url("https://github.com/ParityLock/VoidBox", self.target))
        self.assertTrue(
            _matches_target_repo_url(
                "https://duckduckgo.com/l/?uddg=https%3A%2F%2Fgithub.com%2FParityLock%2FVoidBox",
                self.target,
            )
        )
        self.assertFalse(_matches_target_repo_url("https://github.com/ParityLock/OtherRepo", self.target))

        # Page that only echoes the query inside search controls must NOT trigger false positive
        echo_only_html = (
            '<title>site:github.com/ParityLock/VoidBox - Search</title>'
            '<input value="site:github.com/ParityLock/VoidBox" />'
            '<a href="/search?q=site%3Agithub.com%2FParityLock%2FVoidBox">Next</a>'
        )
        self.assertEqual(_find_matching_href(echo_only_html, self.target), "")

        real_result_html = (
            '<div class="result"><a href="https://github.com/ParityLock/VoidBox">VoidBox</a></div>'
        )
        self.assertEqual(_find_matching_href(real_result_html, self.target), self.target.canonical_url)

        # Bing base64 u=a1 redirect + breadcrumb <cite> parsing
        b64 = base64.urlsafe_b64encode(b"https://github.com/ParityLock/VoidBox").decode("ascii").rstrip("=")
        bing_href = f"https://www.bing.com/ck/a?!&&u=a1{b64}&ntb=1"
        self.assertEqual(decode_bing_redirect(bing_href), "https://github.com/ParityLock/VoidBox")
        self.assertTrue(_matches_target_repo_url(bing_href, self.target))

        cite_html = "<cite>https://github.com › ParityLock › VoidBox</cite>"
        self.assertEqual(_find_matching_href(cite_html, self.target), self.target.canonical_url)

    def test_parallel_indexation_events_and_bot_gate_handling(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            host = request.url.host
            if host == "www.google.com":
                return httpx.Response(429, text="detected unusual traffic from your computer")
            if host == "www.bing.com":
                return httpx.Response(
                    200,
                    text='<li class="b_algo"><cite>https://github.com › ParityLock › VoidBox</cite></li>',
                )
            if host == "html.duckduckgo.com":
                return httpx.Response(
                    200,
                    text='<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fgithub.com%2FParityLock%2FVoidBox">VoidBox</a>',
                )
            if host == "web.archive.org":
                return httpx.Response(
                    200,
                    json=[
                        ["timestamp", "original", "statuscode"],
                        ["20261130181227", "https://github.com/ParityLock/VoidBox", "200"],
                    ],
                )
            return httpx.Response(200, text="<html><body>No results found</body></html>")

        events: list[tuple[str, str]] = []

        async def _run() -> list[IndexCheckResult]:
            cfg = TracerConfig()
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                return await check_repo_indexation(
                    self.target,
                    client,
                    cfg,
                    emit=lambda ev, p: events.append(
                        (ev, p.get("engine") or p["result"].engine)
                    ),
                )

        results = asyncio.run(_run())
        by_eng = {r.engine: r.status for r in results}
        self.assertEqual(by_eng["google"], "unknown")
        self.assertEqual(by_eng["bing"], "indexed")
        self.assertEqual(by_eng["duckduckgo"], "indexed")
        self.assertEqual(by_eng["brave"], "not_indexed")
        self.assertEqual(by_eng["yahoo"], "not_indexed")
        self.assertEqual(by_eng["mojeek"], "not_indexed")
        self.assertEqual(by_eng["wayback"], "indexed")

        starts = [e for e in events if e[0] == "index_check_start"]
        dones = [e for e in events if e[0] == "index_check_done"]
        self.assertEqual(len(starts), 7)
        self.assertEqual(len(dones), 7)

    def test_gui_indexation_strip_states_and_spinner(self) -> None:
        strip = IndexationStrip()
        strip.reset_checking()
        self.assertEqual(strip._badges["google"].state, "checking")

        # Advance spinner ticks without error
        strip._tick_spinners()
        self.assertGreater(strip._badges["google"].glyph._angle, 0)

        strip.set_engine_result(IndexCheckResult("bing", "Bing", "indexed", 85, self.target.canonical_url, "OK"))
        strip.set_engine_result(IndexCheckResult("brave", "Brave", "not_indexed", 90, "", "Missing"))
        self.assertEqual(strip._badges["bing"].state, "indexed")
        self.assertEqual(strip._badges["brave"].state, "not_indexed")


if __name__ == "__main__":
    unittest.main()

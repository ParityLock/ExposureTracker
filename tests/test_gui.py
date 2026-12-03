"""Offscreen PyQt5 GUI tests for live streaming graph, KPI updates, and inspector."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication

from exposuretracer.config import TracerConfig
from exposuretracer.gui.main_window import ExposureTracerWindow
from exposuretracer.models import (
    CollectorStatus,
    Mention,
    RepoTarget,
    RepostEdge,
    ScanReport,
    TrafficSourceEstimate,
    utc_now_iso,
)


class TestExposureTracerGUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_live_streaming_and_final_report_rendering(self) -> None:
        win = ExposureTracerWindow(initial_repo="ParityLock/VoidBox", config=TracerConfig())
        self.assertEqual(win.ed_repo.text(), "ParityLock/VoidBox")

        target = RepoTarget(
            owner="ParityLock",
            repo="VoidBox",
            canonical_url="https://github.com/ParityLock/VoidBox",
            stars=180,
            forks=15,
            language="Python",
        )
        m1 = Mention(
            url="https://reddit.com/r/netsec/comments/101",
            canonical_url="https://reddit.com/r/netsec/comments/101",
            platform="reddit",
            source_collector="reddit",
            title="VoidBox Windows Sandbox analyzer",
            author="u/ParityLock",
            published_at="2026-06-01T10:00:00Z",
            likes=80,
            comments=22,
            exposure_score=74.5,
            is_patient_zero=True,
            is_author_self_post=True,
            confidence="high",
            confidence_reasons=["direct_github_url"],
        )
        m2 = Mention(
            url="https://news.ycombinator.com/item?id=5555",
            canonical_url="https://news.ycombinator.com/item?id=5555",
            platform="hackernews",
            source_collector="hackernews",
            title="Show HN: VoidBox",
            author="sec_dev",
            published_at="2026-06-01T14:00:00Z",
            likes=110,
            comments=40,
            exposure_score=98.2,
            confidence="high",
            confidence_reasons=["direct_github_url"],
        )

        # Simulate live streaming events arriving incrementally
        win._on_engine_event("target_ready", {"target": target})
        win._on_engine_event("collector_start", {"name": "reddit", "label": "Reddit"})
        win._on_engine_event(
            "collector_done",
            {
                "status": CollectorStatus(name="reddit", ok=True, found=1, duration_ms=120),
                "mentions": [m1],
            },
        )
        self.assertIn(m1.canonical_url, win.graph_view._nodes)
        self.assertEqual(win.tbl_mentions.rowCount(), 1)

        # Apply finalized report with repost chain edge
        report = ScanReport(
            target=target,
            scanned_at=utc_now_iso(),
            mentions=[m1, m2],
            patient_zero=m1,
            organic_patient_zero=m2,
            edges=[
                RepostEdge(
                    source_id=m1.canonical_url,
                    target_id=m2.canonical_url,
                    relation="direct_citation",
                    confidence=0.95,
                    reason="Directly links to reddit post",
                )
            ],
            traffic_sources=[
                TrafficSourceEstimate(
                    platform="hackernews",
                    mention_count=1,
                    total_exposure=98.2,
                    share_percent=56.9,
                    top_mention_url=m2.canonical_url,
                ),
                TrafficSourceEstimate(
                    platform="reddit",
                    mention_count=1,
                    total_exposure=74.5,
                    share_percent=43.1,
                    top_mention_url=m1.canonical_url,
                ),
            ],
        )
        win._on_scan_finished(report)

        self.assertTrue(win.btn_export.isEnabled())
        self.assertEqual(win.tbl_mentions.rowCount(), 2)
        self.assertEqual(win.tbl_traffic.rowCount(), 2)
        self.assertIn(m2.canonical_url, win.graph_view._nodes)
        self.assertIn("PATIENT ZERO", win.inspector_browser.toHtml())

        # Table search filter narrows rows cleanly
        win.ed_filter.setText("Show HN")
        self.assertEqual(win.tbl_mentions.rowCount(), 1)
        win.close()


if __name__ == "__main__":
    unittest.main()

"""Tests for exposure scoring, traffic estimation, star spike correlation, config, and SQLite storage."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from exposuretracer.analysis import (
    calculate_exposure_score,
    correlate_star_spikes,
    estimate_traffic_sources,
)
from exposuretracer.config import load_config, write_config_template
from exposuretracer.models import Mention, RepoTarget, ScanReport, utc_now_iso
from exposuretracer.storage import ExposureStore


class TestAnalysisAndStorage(unittest.TestCase):
    def test_traffic_sources_and_star_spike_correlation(self) -> None:
        target = RepoTarget(
            owner="ParityLock",
            repo="VoidBox",
            canonical_url="https://github.com/ParityLock/VoidBox",
        )
        m_hn = Mention(
            url="https://news.ycombinator.com/item?id=1",
            canonical_url="https://news.ycombinator.com/item?id=1",
            platform="hackernews",
            source_collector="hackernews",
            title="Show HN: VoidBox",
            published_at="2026-06-05T09:00:00Z",
            likes=220,
            comments=85,
            confidence="high",
            confidence_reasons=["direct_github_url"],
        )
        m_rd = Mention(
            url="https://reddit.com/r/python/comments/abc",
            canonical_url="https://reddit.com/r/python/comments/abc",
            platform="reddit",
            source_collector="reddit",
            title="VoidBox release",
            published_at="2026-06-02T12:00:00Z",
            likes=18,
            comments=4,
            confidence="high",
            confidence_reasons=["direct_github_url"],
        )
        for m in (m_hn, m_rd):
            m.exposure_score = calculate_exposure_score(m, target)

        self.assertGreater(m_hn.exposure_score, m_rd.exposure_score)

        gh_refs = [{"referrer": "news.ycombinator.com", "count": 900, "uniques": 450}]
        traffic = estimate_traffic_sources([m_hn, m_rd], gh_refs)
        self.assertEqual(traffic[0].platform, "hackernews")
        self.assertEqual(traffic[0].github_referrer_uniques, 450)
        self.assertAlmostEqual(sum(t.share_percent for t in traffic), 100.0, delta=0.3)

        star_history = {
            "2026-06-01": 1,
            "2026-06-02": 3,
            "2026-06-03": 2,
            "2026-06-04": 1,
            "2026-06-05": 68,
            "2026-06-06": 5,
        }
        spikes = correlate_star_spikes(star_history, [m_hn, m_rd])
        self.assertTrue(len(spikes) >= 1)
        self.assertEqual(spikes[0].date, "2026-06-05")
        self.assertIn(m_hn.canonical_url, spikes[0].correlated_mention_ids)

    def test_sqlite_incremental_diff_and_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ExposureStore(Path(tmp) / "tracer.db")
            target = RepoTarget(
                owner="ParityLock",
                repo="VoidBox",
                canonical_url="https://github.com/ParityLock/VoidBox",
            )
            m1 = Mention(
                url="https://news.ycombinator.com/item?id=10",
                canonical_url="https://news.ycombinator.com/item?id=10",
                platform="hackernews",
                source_collector="hackernews",
                title="Show HN: VoidBox",
                published_at="2026-06-01T10:00:00Z",
                likes=10,
                exposure_score=40.0,
            )
            report1 = ScanReport(target=target, scanned_at=utc_now_iso(), mentions=[m1], patient_zero=m1)
            diff1 = store.compute_diff_and_save(report1)
            self.assertIsNone(diff1.previous_scan_at)
            self.assertEqual(diff1.new_mention_ids, [m1.canonical_url])

            # Second scan: m1 gains likes, m2 is brand new
            m1_upd = Mention(
                url=m1.url,
                canonical_url=m1.canonical_url,
                platform="hackernews",
                source_collector="hackernews",
                title=m1.title,
                published_at=m1.published_at,
                likes=55,
                exposure_score=75.0,
            )
            m2 = Mention(
                url="https://bsky.app/profile/dev/post/1",
                canonical_url="https://bsky.app/profile/dev/post/1",
                platform="bluesky",
                source_collector="bluesky",
                title="Check out VoidBox",
                published_at="2026-06-02T10:00:00Z",
                likes=8,
                exposure_score=22.0,
            )
            report2 = ScanReport(target=target, scanned_at=utc_now_iso(), mentions=[m1_upd, m2], patient_zero=m1_upd)
            diff2 = store.compute_diff_and_save(report2)
            self.assertIsNotNone(diff2.previous_scan_at)
            self.assertEqual(diff2.new_mention_ids, [m2.canonical_url])
            self.assertEqual(diff2.updated_mention_ids, [m1.canonical_url])

            loaded = store.load_stored_mentions("ParityLock/VoidBox")
            self.assertEqual(len(loaded), 2)
            hist = store.list_scan_history("ParityLock/VoidBox")
            self.assertEqual(len(hist), 2)

            store.set_http_validators("rss:test", '"etag-1"', "Wed, 01 Jun 2026 00:00:00 GMT")
            etag, lm = store.get_http_validators("rss:test")
            self.assertEqual(etag, '"etag-1"')
            self.assertEqual(lm, "Wed, 01 Jun 2026 00:00:00 GMT")

    def test_config_template_and_env_loading(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path, env_example = write_config_template(root)
            self.assertTrue(cfg_path.is_file())
            self.assertTrue(env_example.is_file())

            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            data["max_concurrency"] = 4
            cfg_path.write_text(json.dumps(data), encoding="utf-8")

            env_file = root / ".env"
            env_file.write_text('BRAVE_API_KEY="test_brave_key"\n', encoding="utf-8")

            loaded = load_config(config_path=cfg_path, env_path=env_file)
            self.assertEqual(loaded.max_concurrency, 4)
            self.assertEqual(loaded.brave_api_key, "test_brave_key")


if __name__ == "__main__":
    unittest.main()

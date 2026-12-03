"""Tests for exporters (CLI/JSON/MD/HTML), Adaptive Watch Scheduler, and alert notifiers."""

from __future__ import annotations

import asyncio
import io
import json
import tempfile
import unittest
from pathlib import Path

import httpx
from rich.console import Console

from exposuretracer.config import TracerConfig
from exposuretracer.exporters import export_json, export_markdown, render_console_report
from exposuretracer.html_report import export_html
from exposuretracer.models import CollectorStatus, Mention, RepoTarget, ScanReport, utc_now_iso
from exposuretracer.notifier import dispatch_alerts
from exposuretracer.watch import AdaptiveWatchScheduler


class TestExportersAndWatch(unittest.TestCase):
    def _sample_report(self) -> ScanReport:
        target = RepoTarget(
            owner="ParityLock",
            repo="VoidBox",
            canonical_url="https://github.com/ParityLock/VoidBox",
            stars=120,
        )
        m = Mention(
            url="https://news.ycombinator.com/item?id=999",
            canonical_url="https://news.ycombinator.com/item?id=999",
            platform="hackernews",
            source_collector="hackernews",
            title="Show HN: VoidBox </script><script>alert(1)</script>",
            snippet="Local Windows Sandbox malware analyzer",
            author="dima",
            published_at="2026-06-01T12:00:00Z",
            likes=45,
            comments=12,
            exposure_score=62.5,
            is_patient_zero=True,
            confidence="high",
            confidence_reasons=["direct_github_url"],
        )
        return ScanReport(
            target=target,
            scanned_at=utc_now_iso(),
            mentions=[m],
            patient_zero=m,
            organic_patient_zero=m,
            collector_statuses=[CollectorStatus(name="hackernews", ok=True, found=1)],
        )

    def test_console_json_md_and_offline_html_exports(self) -> None:
        report = self._sample_report()

        # Rich console rendering
        buf = io.StringIO()
        con = Console(file=buf, force_terminal=False, width=120)
        render_console_report(report, console=con)
        self.assertIn("ParityLock/VoidBox", buf.getvalue())
        self.assertIn("Patient Zero", buf.getvalue())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            jp = export_json(report, root / "report.json")
            mp = export_markdown(report, root / "report.md")
            hp = export_html(report, root / "graph.html")

            parsed_json = json.loads(jp.read_text(encoding="utf-8"))
            self.assertEqual(parsed_json["summary"]["total_mentions"], 1)

            md_text = mp.read_text(encoding="utf-8")
            self.assertIn("# ExposureTracer Report: `ParityLock/VoidBox`", md_text)
            self.assertIn("First Known Source (Patient Zero)", md_text)

            html_text = hp.read_text(encoding="utf-8")
            self.assertIn("Interactive Exposure Spread Graph", html_text)
            # Zero external CDN links in offline HTML report
            self.assertNotIn("cdn.jsdelivr.net", html_text)
            self.assertNotIn("unpkg.com", html_text)
            # Script breakout properly escaped
            self.assertNotIn("</script><script>alert(1)</script>", html_text)
            self.assertIn("<\\/script>", html_text)

    def test_adaptive_watch_scheduler_and_backoff(self) -> None:
        cfg = TracerConfig()
        sched = AdaptiveWatchScheduler(
            ["hackernews", "dorks"],
            cfg,
            interval_override=60,  # too aggressive -> floors should protect dorks
        )
        # Safe floor for dorks >= 900s even when user asks for 60s
        self.assertGreaterEqual(sched.states["dorks"].base_interval, 900)
        self.assertGreaterEqual(sched.states["hackernews"].base_interval, 180)

        now = 1_000_000.0
        self.assertEqual(set(sched.due_collectors(now)), {"hackernews", "dorks"})

        delays = sched.update_from_statuses(
            [
                CollectorStatus(name="hackernews", ok=True, found=1, rate_limited=False),
                CollectorStatus(name="dorks", ok=True, found=0, rate_limited=True),
            ],
            now=now,
        )
        # Rate-limited dorks backs off exponentially (> 2x base interval)
        self.assertGreaterEqual(delays["dorks"], sched.states["dorks"].base_interval * 2)
        self.assertEqual(sched.states["dorks"].consecutive_rate_limits, 1)
        self.assertEqual(sched.states["hackernews"].consecutive_rate_limits, 0)
        self.assertEqual(sched.due_collectors(now + 10), [])

    def test_alert_dispatch_discord_and_telegram(self) -> None:
        report = self._sample_report()
        sent_urls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            sent_urls.append(str(request.url))
            return httpx.Response(204)

        async def _run() -> None:
            cfg = TracerConfig(
                discord_webhook_url="https://discord.com/api/webhooks/1/abc",
                telegram_bot_token="123:token",
                telegram_chat_id="999",
            )
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                res = await dispatch_alerts(cfg, report.target, report.mentions, client)
            self.assertEqual(res, {"discord": True, "telegram": True})
            self.assertEqual(len(sent_urls), 2)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()

"""Rate-limit-safe Watch Mode with per-collector adaptive cooldowns, jitter, and exponential backoff."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import random
import time
from typing import Callable, Iterable

import httpx

from .config import TracerConfig
from .engine import ScanEngine
from .models import CollectorStatus, ScanReport
from .notifier import dispatch_alerts

WatchCallback = Callable[[ScanReport, list[str], dict[str, bool]], None]


@dataclass
class CollectorScheduleState:
    """Tracks per-collector next due time and dynamic backoff on HTTP 429/403."""

    name: str
    base_interval: int
    next_run_ts: float = 0.0
    consecutive_rate_limits: int = 0

    def is_due(self, now: float) -> bool:
        return now >= self.next_run_ts

    def record_result(self, status: CollectorStatus, now: float, jitter_ratio: float = 0.15) -> int:
        """Schedule the next run timestamp; backs off exponentially only on rate limit."""
        if status.rate_limited:
            self.consecutive_rate_limits += 1
            # Exponential backoff capped at 6 hours
            backoff = min(
                21600,
                int(self.base_interval * (2 ** self.consecutive_rate_limits)),
            )
            delay = int(backoff * random.uniform(1.0, 1.0 + jitter_ratio))
        else:
            self.consecutive_rate_limits = 0
            jitter = random.uniform(1.0 - jitter_ratio, 1.0 + jitter_ratio)
            delay = max(60, int(self.base_interval * jitter))

        self.next_run_ts = now + delay
        return delay


class AdaptiveWatchScheduler:
    """Coordinates staggered per-collector polling so strict sources never get banned."""

    def __init__(
        self,
        collector_names: list[str],
        config: TracerConfig,
        interval_override: int | None = None,
    ) -> None:
        self.states: dict[str, CollectorScheduleState] = {}
        for name in collector_names:
            default_iv = config.collector_intervals.get(name, config.watch_base_interval)
            if interval_override is not None:
                # Respect minimum safe floor for rate-sensitive sources even when overridden
                safe_floor = 900 if name in ("dorks", "reddit", "github") else 180
                iv = max(safe_floor, interval_override)
            else:
                iv = default_iv
            self.states[name] = CollectorScheduleState(name=name, base_interval=iv, next_run_ts=0.0)

    def due_collectors(self, now: float | None = None) -> list[str]:
        ts = now if now is not None else time.time()
        return [name for name, st in self.states.items() if st.is_due(ts)]

    def update_from_statuses(self, statuses: list[CollectorStatus], now: float | None = None) -> dict[str, int]:
        ts = now if now is not None else time.time()
        scheduled: dict[str, int] = {}
        for st in statuses:
            state = self.states.get(st.name)
            if state:
                scheduled[st.name] = state.record_result(st, ts)
        return scheduled

    def seconds_until_next_due(self, now: float | None = None) -> float:
        ts = now if now is not None else time.time()
        if not self.states:
            return 60.0
        soonest = min(st.next_run_ts for st in self.states.values())
        return max(1.0, soonest - ts)


async def run_watch_loop(
    engine: ScanEngine,
    repo_input: str,
    include_sources: Iterable[str] | None = None,
    exclude_sources: Iterable[str] | None = None,
    interval_override: int | None = None,
    max_cycles: int | None = None,
    on_cycle: WatchCallback | None = None,
    on_log: Callable[[str], None] | None = None,
) -> None:
    """Continuously monitor a repository with staggered intervals, backoff, and delta alerts."""
    selected = engine.registry.select(include=include_sources, exclude=exclude_sources)
    scheduler = AdaptiveWatchScheduler(
        [c.name for c in selected],
        engine.config,
        interval_override=interval_override,
    )

    cycle = 0
    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=engine.config.request_timeout,
        headers={"User-Agent": engine.config.user_agent},
    ) as client:
        while True:
            due = scheduler.due_collectors()
            if due:
                cycle += 1
                if on_log:
                    on_log(f"[Watch #{cycle}] Polling due collectors: {', '.join(due)}")

                report = await engine.scan(
                    repo_input=repo_input,
                    include_sources=due,
                    use_cache=True,
                    save_to_store=True,
                    client=client,
                )
                next_delays = scheduler.update_from_statuses(report.collector_statuses)

                # Notify only on brand-new mentions after initial baseline scan
                new_ids = set(report.diff.new_mention_ids)
                new_mentions = [m for m in report.mentions if m.canonical_url in new_ids]
                alert_results: dict[str, bool] = {}

                if new_mentions and report.diff.previous_scan_at is not None:
                    alert_results = await dispatch_alerts(
                        engine.config, report.target, new_mentions, client
                    )
                    if on_log:
                        on_log(
                            f"[Watch #{cycle}] {len(new_mentions)} new mention(s) detected. "
                            f"Alerts: {alert_results or 'none configured'}"
                        )
                elif on_log:
                    rl_list = [s.name for s in report.collector_statuses if s.rate_limited]
                    rl_note = f" | Backoff triggered: {', '.join(rl_list)}" if rl_list else ""
                    on_log(
                        f"[Watch #{cycle}] Total cached mentions: {len(report.mentions)} "
                        f"(new: {len(new_mentions)}){rl_note}"
                    )

                if on_cycle:
                    on_cycle(report, due, alert_results)

                if max_cycles is not None and cycle >= max_cycles:
                    break

                if on_log and next_delays:
                    summary = ", ".join(f"{k}:{v // 60}m" for k, v in sorted(next_delays.items()))
                    on_log(f"[Watch #{cycle}] Next collector cooldowns -> {summary}")

            sleep_for = min(scheduler.seconds_until_next_due(), 300.0)
            await asyncio.sleep(sleep_for)

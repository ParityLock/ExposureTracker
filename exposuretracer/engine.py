"""Main async ScanEngine orchestrating collection, enrichment, filtering, clustering, and storage."""

from __future__ import annotations

import asyncio
import time
from typing import Any, Callable, Iterable

import httpx

from .analysis import (
    calculate_exposure_score,
    correlate_star_spikes,
    estimate_traffic_sources,
    identify_patient_zero,
    sort_timeline,
)
from .chains import build_repost_chains
from .clustering import cluster_similar_mentions
from .collectors.base import BaseCollector, CollectorContext
from .collectors.registry import CollectorRegistry, build_default_registry
from .collectors.telegram import enrich_telegram_mentions
from .config import TracerConfig
from .filter import filter_mentions
from .github_insights import fetch_github_insights
from .indexation import check_repo_indexation
from .models import CollectorStatus, IndexCheckResult, Mention, ScanReport, utc_now_iso
from .normalize import deduplicate_mentions
from .storage import ExposureStore
from .target import enrich_target_metadata, parse_repo_input
from .unshortener import unshorten_mention_links

ProgressCallback = Callable[[str], None]
EventCallback = Callable[[str, dict[str, Any]], None]


class ScanEngine:
    """Orchestrates end-to-end repository exposure tracing."""

    def __init__(
        self,
        config: TracerConfig,
        registry: CollectorRegistry | None = None,
        store: ExposureStore | None = None,
    ) -> None:
        self.config = config
        self.registry = registry or build_default_registry(config.plugin_dir)
        self.store = store

    async def scan(
        self,
        repo_input: str,
        include_sources: Iterable[str] | None = None,
        exclude_sources: Iterable[str] | None = None,
        keywords: Iterable[str] | None = None,
        use_cache: bool = True,
        save_to_store: bool = True,
        client: httpx.AsyncClient | None = None,
        on_progress: ProgressCallback | None = None,
        on_event: EventCallback | None = None,
    ) -> ScanReport:
        """Execute a full scan pipeline and return a populated ScanReport."""
        def _emit(event: str, payload: dict[str, Any]) -> None:
            if on_event:
                try:
                    on_event(event, payload)
                except Exception:
                    pass

        target = parse_repo_input(repo_input)
        if keywords:
            target.custom_keywords = [k.strip() for k in keywords if k.strip()]
            from .target import build_search_queries

            target.queries = build_search_queries(target)
        collectors = self.registry.select(include=include_sources, exclude=exclude_sources)

        owns_client = client is None
        http_client = client or httpx.AsyncClient(
            follow_redirects=True,
            timeout=self.config.request_timeout,
            headers={"User-Agent": self.config.user_agent},
        )

        store = self.store
        if store is None and (use_cache or save_to_store):
            store = ExposureStore(self.config.resolved_db_path())

        try:
            if on_progress:
                on_progress(f"Fetching GitHub metadata for {target.full_name}...")
            _emit("phase", {"stage": "metadata", "message": f"Fetching metadata for {target.full_name}..."})
            target = await enrich_target_metadata(target, http_client, self.config)
            _emit("target_ready", {"target": target})

            indexation: list[IndexCheckResult] = []
            if self.config.check_indexation:
                if on_progress:
                    on_progress("Checking search-engine indexation for target GitHub URL...")
                _emit(
                    "phase",
                    {
                        "stage": "indexation",
                        "message": "Checking whether search engines have indexed the GitHub link...",
                    },
                )
                indexation = await check_repo_indexation(
                    target, http_client, self.config, emit=_emit
                )

            ctx = CollectorContext(client=http_client, config=self.config, store=store)

            if on_progress:
                names = ", ".join(c.name for c in collectors)
                on_progress(f"Running {len(collectors)} collectors: {names}")

            raw_mentions, statuses = await self._run_collectors(
                collectors, target, ctx, emit=_emit
            )

            # Merge previously cached mentions for incremental continuity
            if use_cache and store is not None:
                cached_mentions = store.load_stored_mentions(target.full_name)
                if cached_mentions:
                    raw_mentions.extend(cached_mentions)

            if on_progress:
                on_progress(f"Normalizing & unshortening links ({len(raw_mentions)} raw hits)...")
            _emit(
                "phase",
                {
                    "stage": "unshorten",
                    "message": f"Normalizing & unshortening links ({len(raw_mentions)} raw hits)...",
                },
            )

            deduped = deduplicate_mentions(raw_mentions)

            # Enrich Telegram embeds (timestamps, view counts, links)
            await enrich_telegram_mentions(
                deduped,
                http_client,
                self.config.user_agent,
                timeout=self.config.request_timeout,
            )

            # Resolve shortened URLs (t.co, lnkd.in, bit.ly, etc.)
            await unshorten_mention_links(deduped, http_client, self.config, store=store)

            # Filter false positives
            verified, rejected_count = filter_mentions(
                deduped,
                target,
                min_confidence=self.config.min_confidence,
            )

            # Score exposure & sort timeline
            for m in verified:
                m.exposure_score = calculate_exposure_score(m, target)
            verified = sort_timeline(verified)

            # Patient Zero detection
            patient_zero, organic_pz = identify_patient_zero(verified, target)

            # Text similarity duplicate clustering
            clusters = cluster_similar_mentions(verified)

            # Repost chains DAG
            edges = build_repost_chains(verified, clusters, patient_zero=patient_zero)

            # GitHub Traffic Referrers & Stargazer velocity
            star_history: dict[str, int] = {}
            github_referrers: list[dict] = []
            if self.config.include_github_insights:
                if on_progress:
                    on_progress("Fetching GitHub star velocity & traffic insights...")
                _emit("phase", {"stage": "insights", "message": "Fetching GitHub star velocity & traffic..."})
                star_history, github_referrers = await fetch_github_insights(
                    target, http_client, self.config
                )

            traffic_sources = estimate_traffic_sources(verified, github_referrers)
            star_spikes = correlate_star_spikes(star_history, verified)

            report = ScanReport(
                target=target,
                scanned_at=utc_now_iso(),
                mentions=verified,
                rejected_count=rejected_count,
                patient_zero=patient_zero,
                organic_patient_zero=organic_pz,
                clusters=clusters,
                edges=edges,
                traffic_sources=traffic_sources,
                star_history=star_history,
                star_spikes=star_spikes,
                github_referrers=github_referrers,
                indexation=indexation,
                collector_statuses=statuses,
            )

            if save_to_store and store is not None:
                report.diff = store.compute_diff_and_save(report)

            _emit("report_ready", {"report": report})
            return report
        finally:
            if owns_client:
                await http_client.aclose()

    async def _run_collectors(
        self,
        collectors: list[BaseCollector],
        target,
        ctx: CollectorContext,
        emit: EventCallback | None = None,
    ) -> tuple[list[Mention], list[CollectorStatus]]:
        sem = asyncio.Semaphore(max(1, self.config.max_concurrency))

        async def _run_one(col: BaseCollector) -> tuple[list[Mention], CollectorStatus]:
            t0 = time.perf_counter()
            if not col.is_available(self.config):
                st = CollectorStatus(name=col.name, ok=True, skipped=True)
                if emit:
                    emit("collector_done", {"status": st, "mentions": []})
                return [], st
            async with sem:
                if emit:
                    emit("collector_start", {"name": col.name, "label": col.label})
                try:
                    res = await col.collect(target, ctx)
                    dur = int((time.perf_counter() - t0) * 1000)
                    st = CollectorStatus(
                        name=col.name,
                        ok=True,
                        found=len(res.mentions),
                        duration_ms=dur,
                        rate_limited=res.rate_limited,
                        error=res.warning,
                    )
                    if emit:
                        # Lightweight preview dedup/filter so live graph shows clean nodes immediately
                        preview_dedup = deduplicate_mentions(list(res.mentions))
                        preview_ok, _ = filter_mentions(
                            preview_dedup, target, min_confidence=self.config.min_confidence
                        )
                        for m in preview_ok:
                            m.exposure_score = calculate_exposure_score(m, target)
                        emit("collector_done", {"status": st, "mentions": preview_ok})
                    return res.mentions, st
                except Exception as exc:
                    dur = int((time.perf_counter() - t0) * 1000)
                    st = CollectorStatus(
                        name=col.name,
                        ok=False,
                        found=0,
                        duration_ms=dur,
                        error=str(exc)[:200],
                    )
                    if emit:
                        emit("collector_done", {"status": st, "mentions": []})
                    return [], st

        gathered = await asyncio.gather(*(_run_one(c) for c in collectors))
        all_mentions: list[Mention] = []
        statuses: list[CollectorStatus] = []
        for mentions, status in gathered:
            all_mentions.extend(mentions)
            statuses.append(status)
        return all_mentions, statuses

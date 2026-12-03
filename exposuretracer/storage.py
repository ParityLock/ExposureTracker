"""SQLite local cache for incremental scans, diffing, URL unshortening, and watch state."""

from __future__ import annotations

from contextlib import contextmanager
import json
import sqlite3
from pathlib import Path
from typing import Any, Iterator

from .models import Mention, ScanDiff, ScanReport, utc_now_iso


class ExposureStore:
    """Lightweight SQLite persistence layer."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS scans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    repo_full_name TEXT NOT NULL,
                    scanned_at TEXT NOT NULL,
                    total_mentions INTEGER NOT NULL,
                    total_exposure REAL NOT NULL,
                    patient_zero_url TEXT,
                    summary_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS mentions (
                    repo_full_name TEXT NOT NULL,
                    canonical_url TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    title TEXT NOT NULL,
                    author TEXT NOT NULL,
                    published_at TEXT,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    likes INTEGER NOT NULL DEFAULT 0,
                    comments INTEGER NOT NULL DEFAULT 0,
                    reposts INTEGER NOT NULL DEFAULT 0,
                    views INTEGER NOT NULL DEFAULT 0,
                    exposure_score REAL NOT NULL DEFAULT 0.0,
                    confidence TEXT NOT NULL DEFAULT 'medium',
                    mention_json TEXT NOT NULL,
                    PRIMARY KEY (repo_full_name, canonical_url)
                );

                CREATE TABLE IF NOT EXISTS url_cache (
                    short_url TEXT PRIMARY KEY,
                    resolved_url TEXT NOT NULL,
                    checked_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS http_cache (
                    cache_key TEXT PRIMARY KEY,
                    etag TEXT,
                    last_modified TEXT,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_scans_repo ON scans(repo_full_name, scanned_at DESC);
                CREATE INDEX IF NOT EXISTS idx_mentions_repo ON mentions(repo_full_name, published_at);
                """
            )

    def get_cached_unshortened(self, short_url: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT resolved_url FROM url_cache WHERE short_url = ?",
                (short_url,),
            ).fetchone()
            return str(row["resolved_url"]) if row else None

    def set_cached_unshortened(self, short_url: str, resolved_url: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO url_cache (short_url, resolved_url, checked_at)
                VALUES (?, ?, ?)
                ON CONFLICT(short_url) DO UPDATE SET
                    resolved_url = excluded.resolved_url,
                    checked_at = excluded.checked_at
                """,
                (short_url, resolved_url, utc_now_iso()),
            )

    def get_http_validators(self, cache_key: str) -> tuple[str | None, str | None]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT etag, last_modified FROM http_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if not row:
                return None, None
            return row["etag"], row["last_modified"]

    def set_http_validators(
        self, cache_key: str, etag: str | None, last_modified: str | None
    ) -> None:
        if not etag and not last_modified:
            return
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO http_cache (cache_key, etag, last_modified, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    etag = COALESCE(excluded.etag, http_cache.etag),
                    last_modified = COALESCE(excluded.last_modified, http_cache.last_modified),
                    updated_at = excluded.updated_at
                """,
                (cache_key, etag, last_modified, utc_now_iso()),
            )

    def compute_diff_and_save(self, report: ScanReport) -> ScanDiff:
        """Compare current scan mentions against stored DB, persist updates, and return ScanDiff."""
        repo_key = report.target.full_name.lower()
        diff = ScanDiff()

        with self._connect() as conn:
            prev_scan = conn.execute(
                "SELECT scanned_at FROM scans WHERE repo_full_name = ? ORDER BY id DESC LIMIT 1",
                (repo_key,),
            ).fetchone()
            if prev_scan:
                diff.previous_scan_at = str(prev_scan["scanned_at"])

            existing_rows = {
                str(r["canonical_url"]): r
                for r in conn.execute(
                    "SELECT canonical_url, likes, comments, reposts, views FROM mentions WHERE repo_full_name = ?",
                    (repo_key,),
                ).fetchall()
            }

            now = report.scanned_at
            for m in report.mentions:
                old = existing_rows.get(m.canonical_url)
                if old is None:
                    diff.new_mention_ids.append(m.canonical_url)
                else:
                    old_eng = (
                        int(old["likes"])
                        + int(old["comments"])
                        + int(old["reposts"])
                        + int(old["views"])
                    )
                    new_eng = m.likes + m.comments + m.reposts + m.views
                    if new_eng > old_eng:
                        diff.updated_mention_ids.append(m.canonical_url)

                conn.execute(
                    """
                    INSERT INTO mentions (
                        repo_full_name, canonical_url, platform, title, author,
                        published_at, first_seen_at, last_seen_at,
                        likes, comments, reposts, views,
                        exposure_score, confidence, mention_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(repo_full_name, canonical_url) DO UPDATE SET
                        platform = excluded.platform,
                        title = excluded.title,
                        author = excluded.author,
                        published_at = COALESCE(excluded.published_at, mentions.published_at),
                        last_seen_at = excluded.last_seen_at,
                        likes = MAX(mentions.likes, excluded.likes),
                        comments = MAX(mentions.comments, excluded.comments),
                        reposts = MAX(mentions.reposts, excluded.reposts),
                        views = MAX(mentions.views, excluded.views),
                        exposure_score = excluded.exposure_score,
                        confidence = excluded.confidence,
                        mention_json = excluded.mention_json
                    """,
                    (
                        repo_key,
                        m.canonical_url,
                        m.platform,
                        m.title,
                        m.author,
                        m.published_at,
                        now,
                        now,
                        m.likes,
                        m.comments,
                        m.reposts,
                        m.views,
                        m.exposure_score,
                        m.confidence,
                        json.dumps(m.to_dict(), ensure_ascii=False),
                    ),
                )

            total_exposure = round(sum(m.exposure_score for m in report.mentions), 2)
            summary_payload = {
                "total_mentions": len(report.mentions),
                "total_exposure": total_exposure,
                "platforms": sorted({m.platform for m in report.mentions}),
                "new_count": len(diff.new_mention_ids),
            }
            conn.execute(
                """
                INSERT INTO scans (
                    repo_full_name, scanned_at, total_mentions, total_exposure,
                    patient_zero_url, summary_json
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    repo_key,
                    now,
                    len(report.mentions),
                    total_exposure,
                    report.patient_zero.canonical_url if report.patient_zero else None,
                    json.dumps(summary_payload),
                ),
            )

        return diff

    def load_stored_mentions(self, repo_full_name: str) -> list[Mention]:
        """Load previously cached mentions for incremental merging."""
        repo_key = repo_full_name.lower()
        results: list[Mention] = []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT mention_json FROM mentions WHERE repo_full_name = ? ORDER BY published_at ASC",
                (repo_key,),
            ).fetchall()
        for row in rows:
            try:
                data = json.loads(row["mention_json"])
            except json.JSONDecodeError:
                continue
            results.append(
                Mention(
                    url=data.get("url", ""),
                    canonical_url=data.get("canonical_url", ""),
                    platform=data.get("platform", "web"),
                    source_collector=data.get("source_collector", "cache"),
                    title=data.get("title", ""),
                    snippet=data.get("snippet", ""),
                    author=data.get("author", ""),
                    published_at=data.get("published_at"),
                    discovered_at=data.get("discovered_at", utc_now_iso()),
                    likes=int(data.get("likes", 0)),
                    comments=int(data.get("comments", 0)),
                    reposts=int(data.get("reposts", 0)),
                    views=int(data.get("views", 0)),
                    author_reach=int(data.get("author_reach", 0)),
                    outbound_links=list(data.get("outbound_links", [])),
                    resolved_links=list(data.get("resolved_links", [])),
                    matched_query=data.get("matched_query", ""),
                    confidence=data.get("confidence", "medium"),
                    confidence_reasons=list(data.get("confidence_reasons", [])),
                    exposure_score=float(data.get("exposure_score", 0.0)),
                    cluster_id=data.get("cluster_id"),
                    is_patient_zero=bool(data.get("is_patient_zero", False)),
                    is_author_self_post=bool(data.get("is_author_self_post", False)),
                    duplicate_urls=list(data.get("duplicate_urls", [])),
                    collectors_seen=list(data.get("collectors_seen", ["cache"])),
                )
            )
        return results

    def list_scan_history(self, repo_full_name: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        """List recent scan history entries."""
        with self._connect() as conn:
            if repo_full_name:
                rows = conn.execute(
                    """
                    SELECT repo_full_name, scanned_at, total_mentions, total_exposure, patient_zero_url, summary_json
                    FROM scans WHERE repo_full_name = ? ORDER BY id DESC LIMIT ?
                    """,
                    (repo_full_name.lower(), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT repo_full_name, scanned_at, total_mentions, total_exposure, patient_zero_url, summary_json
                    FROM scans ORDER BY id DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()

        history: list[dict[str, Any]] = []
        for row in rows:
            summary = {}
            try:
                summary = json.loads(row["summary_json"])
            except json.JSONDecodeError:
                pass
            history.append(
                {
                    "repo": row["repo_full_name"],
                    "scanned_at": row["scanned_at"],
                    "total_mentions": row["total_mentions"],
                    "total_exposure": row["total_exposure"],
                    "patient_zero_url": row["patient_zero_url"],
                    "new_count": summary.get("new_count", 0),
                    "platforms": summary.get("platforms", []),
                }
            )
        return history

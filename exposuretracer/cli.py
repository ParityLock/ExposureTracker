"""Command-line interface for ExposureTracer."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from rich.console import Console
from rich.table import Table

from . import __app_name__, __version__
from .collectors.registry import build_default_registry
from .config import load_config, write_config_template
from .engine import ScanEngine
from .exporters import export_json, export_markdown, render_console_report
from .html_report import export_html
from .storage import ExposureStore
from .watch import run_watch_loop

_KNOWN_SUBCOMMANDS = {"scan", "watch", "history", "sources", "init-config"}


def _split_csv(value: str | None) -> list[str] | None:
    if not value:
        return None
    parts = [p.strip() for p in value.split(",") if p.strip()]
    return parts or None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exposuretracer",
        description="ExposureTracer — Track how a GitHub repository spreads across the internet before Google indexes it.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"{__app_name__} {__version__}",
    )

    sub = parser.add_subparsers(dest="command")

    # scan
    p_scan = sub.add_parser("scan", help="Scan platforms for repository mentions and build reports")
    p_scan.add_argument("repo", help="GitHub URL or 'owner/repo'")
    p_scan.add_argument("-k", "--keywords", help="Optional comma-separated exact keywords to search alongside repo URL")
    p_scan.add_argument("--sources", help="Comma-separated collectors to run (e.g. hackernews,reddit,bluesky,dorks)")
    p_scan.add_argument("--exclude", help="Comma-separated collectors to skip")
    p_scan.add_argument("--min-confidence", choices=["high", "medium", "low"], help="Minimum noise-filter confidence")
    p_scan.add_argument("--strict", action="store_true", help="Shorthand for --min-confidence high")
    p_scan.add_argument("--no-unshorten", action="store_true", help="Disable redirect unshortening (t.co, lnkd.in, bit.ly)")
    p_scan.add_argument("--no-index-check", action="store_true", help="Skip pre-scan search engine indexation check")
    p_scan.add_argument("--no-insights", action="store_true", help="Skip GitHub star velocity & traffic referrer API")
    p_scan.add_argument("--no-cache", action="store_true", help="Do not merge previously cached SQLite mentions")
    p_scan.add_argument("--diff-only", action="store_true", help="Display only new mentions since the last scan")
    p_scan.add_argument("--json", dest="json_out", help="Export full structured JSON report to path")
    p_scan.add_argument("--md", dest="md_out", help="Export Markdown report to path")
    p_scan.add_argument("--html", dest="html_out", help="Export offline interactive HTML graph/timeline report to path")
    p_scan.add_argument("--out-dir", help="Export all 3 report formats (json, md, html) into a directory")
    p_scan.add_argument("--config", help="Path to custom config.json")
    p_scan.add_argument("--db", help="Path to SQLite cache DB")
    p_scan.add_argument("--plugin-dir", help="Directory containing custom collector plugins")

    # watch
    p_watch = sub.add_parser("watch", help="Rate-limit-safe adaptive Watch Mode with Discord/Telegram alerts")
    p_watch.add_argument("repo", help="GitHub URL or 'owner/repo'")
    p_watch.add_argument("--sources", help="Comma-separated collectors to monitor")
    p_watch.add_argument("--exclude", help="Comma-separated collectors to skip")
    p_watch.add_argument("--interval", type=int, help="Override base polling interval in seconds (safe floors enforced)")
    p_watch.add_argument("--max-cycles", type=int, help="Stop after N watch cycles (useful for cron/CI)")
    p_watch.add_argument("--html", dest="html_out", help="Continuously refresh interactive HTML report after each cycle")
    p_watch.add_argument("--config", help="Path to custom config.json")
    p_watch.add_argument("--db", help="Path to SQLite cache DB")

    # history
    p_hist = sub.add_parser("history", help="Inspect stored scan history from the local SQLite database")
    p_hist.add_argument("repo", nargs="?", help="Optional 'owner/repo' filter")
    p_hist.add_argument("--limit", type=int, default=20, help="Max scan records to show")
    p_hist.add_argument("--db", help="Path to SQLite cache DB")

    # sources
    p_src = sub.add_parser("sources", help="List available modular collectors and default watch cooldowns")
    p_src.add_argument("--config", help="Path to custom config.json")
    p_src.add_argument("--plugin-dir", help="Directory containing custom collector plugins")

    # init-config
    p_init = sub.add_parser("init-config", help="Create starter config.json and .env.example in current directory")
    p_init.add_argument("--dir", dest="target_dir", help="Target directory (defaults to current working directory)")

    return parser


def _normalize_argv(argv: list[str]) -> list[str]:
    """Allow shorthand `exposuretracer owner/repo [flags]` without typing `scan`."""
    if not argv:
        return ["--help"]
    first = argv[0]
    if first in ("-h", "--help", "--version") or first in _KNOWN_SUBCOMMANDS:
        return argv
    if not first.startswith("-"):
        return ["scan", *argv]
    return argv


def _cmd_sources(args: argparse.Namespace, console: Console) -> int:
    cfg = load_config(args.config)
    plugin_dir = args.plugin_dir or cfg.plugin_dir
    reg = build_default_registry(plugin_dir)

    table = Table(title="Available ExposureTracer Collectors")
    table.add_column("Name", style="bold cyan")
    table.add_column("Label")
    table.add_column("Watch Cooldown", justify="right")
    table.add_column("Description")

    for col in reg.all():
        iv = cfg.collector_intervals.get(col.name, col.default_interval_seconds)
        table.add_row(col.name, col.label, f"{iv // 60} min", col.description)

    console.print(table)
    return 0


def _cmd_history(args: argparse.Namespace, console: Console) -> int:
    cfg = load_config()
    db_path = Path(args.db) if args.db else cfg.resolved_db_path()
    store = ExposureStore(db_path)
    rows = store.list_scan_history(args.repo, limit=args.limit)

    if not rows:
        console.print(f"[dim]No scan history found in {db_path}.[/dim]")
        return 0

    table = Table(title=f"Scan History ({db_path})")
    table.add_column("Scanned At (UTC)", style="dim")
    table.add_column("Repository", style="bold cyan")
    table.add_column("Mentions", justify="right")
    table.add_column("New", justify="right", style="green")
    table.add_column("Exposure", justify="right", style="yellow")
    table.add_column("Patient Zero", overflow="fold")

    for r in rows:
        table.add_row(
            str(r["scanned_at"]),
            str(r["repo"]),
            str(r["total_mentions"]),
            f"+{r['new_count']}",
            f"{float(r['total_exposure']):.1f}",
            str(r["patient_zero_url"] or "-"),
        )
    console.print(table)
    return 0


def _cmd_init_config(args: argparse.Namespace, console: Console) -> int:
    target = Path(args.target_dir) if args.target_dir else Path.cwd()
    cfg_path, env_path = write_config_template(target)
    console.print(f"[green]Created/verified:[/green] {cfg_path}")
    console.print(f"[green]Created/verified:[/green] {env_path}")
    return 0


async def _cmd_scan(args: argparse.Namespace, console: Console) -> int:
    cfg = load_config(args.config)
    if args.db:
        cfg.db_path = args.db
    if args.plugin_dir:
        cfg.plugin_dir = args.plugin_dir
    if args.strict:
        cfg.min_confidence = "high"
    elif args.min_confidence:
        cfg.min_confidence = args.min_confidence
    if args.no_unshorten:
        cfg.unshorten_urls = False
    if args.no_index_check:
        cfg.check_indexation = False
    if args.no_insights:
        cfg.include_github_insights = False

    engine = ScanEngine(cfg)
    with console.status("[cyan]Tracing repository exposure...[/cyan]") as status:
        report = await engine.scan(
            repo_input=args.repo,
            include_sources=_split_csv(args.sources),
            exclude_sources=_split_csv(args.exclude),
            keywords=_split_csv(args.keywords),
            use_cache=not args.no_cache,
            save_to_store=True,
            on_progress=lambda msg: status.update(f"[cyan]{msg}[/cyan]"),
        )

    render_console_report(report, console=console, diff_only=args.diff_only)

    safe_slug = report.target.full_name.replace("/", "_")
    if args.out_dir:
        out_dir = Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        j = export_json(report, out_dir / f"{safe_slug}_report.json")
        m = export_markdown(report, out_dir / f"{safe_slug}_report.md")
        h = export_html(report, out_dir / f"{safe_slug}_graph.html")
        console.print(f"[green]Exported reports:[/green]\n  JSON: {j}\n  MD:   {m}\n  HTML: {h}")
    else:
        if args.json_out:
            p = export_json(report, args.json_out)
            console.print(f"[green]JSON report saved:[/green] {p}")
        if args.md_out:
            p = export_markdown(report, args.md_out)
            console.print(f"[green]Markdown report saved:[/green] {p}")
        if args.html_out:
            p = export_html(report, args.html_out)
            console.print(f"[green]Interactive HTML report saved:[/green] {p}")
    return 0


async def _cmd_watch(args: argparse.Namespace, console: Console) -> int:
    cfg = load_config(args.config)
    if args.db:
        cfg.db_path = args.db
    engine = ScanEngine(cfg)

    def _on_cycle(report, _due, _alerts) -> None:
        if args.html_out:
            export_html(report, args.html_out)

    console.print(
        f"[bold cyan]Starting adaptive Watch Mode for {args.repo}[/bold cyan] "
        "(Ctrl+C to stop)"
    )
    try:
        await run_watch_loop(
            engine=engine,
            repo_input=args.repo,
            include_sources=_split_csv(args.sources),
            exclude_sources=_split_csv(args.exclude),
            interval_override=args.interval,
            max_cycles=args.max_cycles,
            on_cycle=_on_cycle,
            on_log=lambda line: console.print(line),
        )
    except KeyboardInterrupt:
        console.print("\n[yellow]Watch Mode stopped by user.[/yellow]")
    return 0


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(_normalize_argv(raw_argv))
    console = Console()

    try:
        if args.command == "sources":
            return _cmd_sources(args, console)
        if args.command == "history":
            return _cmd_history(args, console)
        if args.command == "init-config":
            return _cmd_init_config(args, console)
        if args.command == "scan":
            return asyncio.run(_cmd_scan(args, console))
        if args.command == "watch":
            return asyncio.run(_cmd_watch(args, console))
        parser.print_help()
        return 0
    except ValueError as exc:
        console.print(f"[bold red]Error:[/bold red] {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

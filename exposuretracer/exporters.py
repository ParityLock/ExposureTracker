"""Console (Rich), JSON, and Markdown report exporters."""

from __future__ import annotations

import json
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from .models import ScanReport


def render_console_report(
    report: ScanReport,
    console: Console | None = None,
    diff_only: bool = False,
) -> None:
    """Render a clean, structured terminal report using Rich."""
    out = console or Console()
    t = report.target

    new_ids = set(report.diff.new_mention_ids)
    mentions = (
        [m for m in report.mentions if m.canonical_url in new_ids]
        if diff_only and report.diff.previous_scan_at is not None
        else report.mentions
    )

    total_exp = sum(m.exposure_score for m in report.mentions)
    platforms = sorted({m.platform for m in report.mentions})

    header_lines = [
        f"[bold cyan]{t.full_name}[/bold cyan]  [dim]{t.canonical_url}[/dim]",
        f"Stars: [bold]{t.stars}[/bold] | Forks: [bold]{t.forks}[/bold] | "
        f"Mentions: [bold green]{len(report.mentions)}[/bold green] "
        f"(filtered noise: {report.rejected_count}) | "
        f"Platforms: [bold]{len(platforms)}[/bold] | "
        f"Total Exposure: [bold yellow]{total_exp:.1f}[/bold yellow]",
    ]
    if report.diff.previous_scan_at:
        header_lines.append(
            f"Delta since {report.diff.previous_scan_at}: "
            f"[bold green]+{len(report.diff.new_mention_ids)} new[/bold green], "
            f"[cyan]{len(report.diff.updated_mention_ids)} updated[/cyan]"
        )
    if report.indexation:
        idx_parts: list[str] = []
        for item in report.indexation:
            if item.status == "indexed":
                idx_parts.append(f"[bold green]{item.label}: YES[/bold green]")
            elif item.status == "not_indexed":
                idx_parts.append(f"[bold red]{item.label}: NO[/bold red]")
            else:
                idx_parts.append(f"[yellow]{item.label}: ?[/yellow]")
        header_lines.append("Repo Indexed: " + " | ".join(idx_parts))
    if report.patient_zero:
        pz = report.patient_zero
        tag = "self-post" if pz.is_author_self_post else "external"
        header_lines.append(
            f"Patient Zero ({tag}): [bold magenta][{pz.platform.upper()}][/bold magenta] "
            f"{pz.published_at or 'undated'} by {pz.author or 'unknown'} -> {pz.canonical_url}"
        )
    if (
        report.organic_patient_zero
        and report.patient_zero
        and report.organic_patient_zero.canonical_url != report.patient_zero.canonical_url
    ):
        opz = report.organic_patient_zero
        header_lines.append(
            f"First Organic Source: [bold green][{opz.platform.upper()}][/bold green] "
            f"{opz.published_at or 'undated'} by {opz.author or 'unknown'} -> {opz.canonical_url}"
        )

    out.print(Panel("\n".join(header_lines), title="ExposureTracer Summary", border_style="cyan"))

    # Likely Traffic Sources
    if report.traffic_sources:
        ts_table = Table(title="Likely Traffic Sources", show_lines=False)
        ts_table.add_column("Platform", style="bold cyan")
        ts_table.add_column("Mentions", justify="right")
        ts_table.add_column("Exposure", justify="right", style="yellow")
        ts_table.add_column("Share", justify="right", style="green")
        ts_table.add_column("GH Referrer Uniques", justify="right")
        ts_table.add_column("Top Source", overflow="fold")

        for ts in report.traffic_sources[:10]:
            bar_len = max(1, int(ts.share_percent / 5))
            share_cell = f"{ts.share_percent:5.1f}% {'#' * bar_len}"
            ts_table.add_row(
                ts.platform,
                str(ts.mention_count),
                f"{ts.total_exposure:.1f}",
                share_cell,
                str(ts.github_referrer_uniques) if ts.github_referrer_uniques else "-",
                ts.top_mention_url or "-",
            )
        out.print(ts_table)

    # Chronological Exposure Timeline
    tl_title = "New Mentions (Diff)" if diff_only else "Exposure Timeline (Chronological)"
    tl_table = Table(title=tl_title, show_lines=False)
    tl_table.add_column("Date (UTC)", style="dim", no_wrap=True)
    tl_table.add_column("Platform", style="bold")
    tl_table.add_column("Score", justify="right", style="yellow")
    tl_table.add_column("Eng", justify="right")
    tl_table.add_column("Author", max_width=18, overflow="ellipsis")
    tl_table.add_column("Title & URL", overflow="fold")

    if not mentions:
        out.print("[dim]No mentions matched the active filter criteria.[/dim]")
    else:
        for m in mentions[:60]:
            badges: list[str] = []
            if m.is_patient_zero:
                badges.append("[bold magenta]P0[/bold magenta]")
            if m.canonical_url in new_ids and report.diff.previous_scan_at:
                badges.append("[bold green]NEW[/bold green]")
            if m.cluster_id:
                badges.append(f"[cyan]{m.cluster_id}[/cyan]")
            prefix = (" ".join(badges) + " ") if badges else ""
            date_str = (m.published_at or "undated")[:16].replace("T", " ")
            eng_str = f"{m.likes}/{m.comments}/{m.reposts}"
            if m.views:
                eng_str += f" ({m.views}v)"
            tl_table.add_row(
                date_str,
                m.platform,
                f"{m.exposure_score:.1f}",
                eng_str,
                m.author or "-",
                f"{prefix}{m.title[:90]}\n[dim]{m.canonical_url}[/dim]",
            )
        out.print(tl_table)

    # Star Velocity Spikes
    if report.star_spikes:
        sp_table = Table(title="Correlated GitHub Star Spikes")
        sp_table.add_column("Date")
        sp_table.add_column("Stars Gained", justify="right", style="bold yellow")
        sp_table.add_column("Z-Score", justify="right")
        sp_table.add_column("Likely Drivers", overflow="fold")
        for sp in report.star_spikes[:8]:
            drivers = ", ".join(sp.correlated_mention_ids[:2]) or "No mention matched in window"
            sp_table.add_row(sp.date, f"+{sp.stars_gained}", f"{sp.z_score:.2f}", drivers)
        out.print(sp_table)

    # Collector Diagnostics
    if report.collector_statuses:
        diag = []
        for st in report.collector_statuses:
            if st.skipped:
                diag.append(f"[dim]{st.name}:skip[/dim]")
            elif st.rate_limited:
                diag.append(f"[yellow]{st.name}:{st.found}(429)[/yellow]")
            elif not st.ok:
                diag.append(f"[red]{st.name}:err[/red]")
            else:
                diag.append(f"[green]{st.name}:{st.found}[/green]")
        out.print("Collectors: " + " | ".join(diag))


def export_json(report: ScanReport, output_path: str | Path) -> Path:
    """Write full structured scan report as UTF-8 JSON."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return path


def _md_escape(text: str) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ").strip()


def render_markdown_report(report: ScanReport) -> str:
    """Render a GitHub-flavored Markdown exposure report."""
    t = report.target
    total_exp = sum(m.exposure_score for m in report.mentions)
    platforms = sorted({m.platform for m in report.mentions})

    lines: list[str] = [
        f"# ExposureTracer Report: `{t.full_name}`",
        "",
        f"- **Repository:** [{t.full_name}]({t.canonical_url})",
        f"- **Scanned At (UTC):** `{report.scanned_at}`",
        f"- **GitHub Stats:** {t.stars} stars | {t.forks} forks | Language: `{t.language or 'N/A'}`",
        f"- **Verified Mentions:** {len(report.mentions)} (rejected noise: {report.rejected_count})",
        f"- **Platforms Detected:** {', '.join(platforms) if platforms else 'None'}",
        f"- **Total Exposure Score:** `{total_exp:.1f}`",
        "",
    ]

    if report.indexation:
        lines.extend(
            [
                "## Search Engine Indexation (Target Repo URL)",
                "",
                "| Search Engine | Status | Latency | Notes |",
                "| :--- | :--- | ---: | :--- |",
            ]
        )
        for idx in report.indexation:
            st_lbl = {"indexed": "Indexed", "not_indexed": "Not Indexed"}.get(idx.status, "Unknown / Gate")
            lines.append(
                f"| **{idx.label}** | `{st_lbl}` | {idx.duration_ms} ms | {_md_escape(idx.detail)} |"
            )
        lines.append("")

    if report.patient_zero:
        pz = report.patient_zero
        kind = "Author self-post" if pz.is_author_self_post else "External organic source"
        lines.extend(
            [
                "## First Known Source (Patient Zero)",
                "",
                f"- **Type:** {kind}",
                f"- **Platform:** `{pz.platform}`",
                f"- **Timestamp (UTC):** `{pz.published_at or 'undated'}`",
                f"- **Author:** `{pz.author or 'unknown'}`",
                f"- **Title:** {_md_escape(pz.title)}",
                f"- **URL:** {pz.canonical_url}",
                "",
            ]
        )

    if report.traffic_sources:
        lines.extend(
            [
                "## Likely Traffic Sources",
                "",
                "| Platform | Mentions | Exposure Score | Share | GH Referrer Uniques | Top Mention |",
                "| :--- | ---: | ---: | ---: | ---: | :--- |",
            ]
        )
        for ts in report.traffic_sources:
            top = f"[link]({ts.top_mention_url})" if ts.top_mention_url else "-"
            lines.append(
                f"| `{ts.platform}` | {ts.mention_count} | {ts.total_exposure:.1f} | "
                f"{ts.share_percent:.1f}% | {ts.github_referrer_uniques or '-'} | {top} |"
            )
        lines.append("")

    if report.star_spikes:
        lines.extend(
            [
                "## Correlated Star Velocity Spikes",
                "",
                "| Date | Stars Gained | Baseline Avg | Z-Score | Correlated Mentions |",
                "| :--- | ---: | ---: | ---: | :--- |",
            ]
        )
        for sp in report.star_spikes:
            corr = ", ".join(sp.correlated_mention_ids[:3]) or "-"
            lines.append(
                f"| `{sp.date}` | +{sp.stars_gained} | {sp.baseline_avg:.1f} | {sp.z_score:.2f} | {corr} |"
            )
        lines.append("")

    if report.clusters:
        lines.extend(
            [
                "## Duplicate & Cross-Post Clusters",
                "",
                "| Cluster | Size | Platforms | Avg Similarity | Canonical Origin |",
                "| :--- | ---: | :--- | ---: | :--- |",
            ]
        )
        for cl in report.clusters:
            lines.append(
                f"| `{cl.cluster_id}` | {len(cl.member_ids)} | {', '.join(cl.platforms)} | "
                f"{cl.similarity_avg:.2f} | [{_md_escape(cl.representative_title)[:60]}]({cl.canonical_mention_id}) |"
            )
        lines.append("")

    if report.edges:
        lines.extend(
            [
                "## Repost Chains (Top Propagation Edges)",
                "",
                "| Relation | Confidence | From | To | Reason |",
                "| :--- | ---: | :--- | :--- | :--- |",
            ]
        )
        for edge in report.edges[:30]:
            lines.append(
                f"| `{edge.relation}` | {edge.confidence:.2f} | {edge.source_id} | "
                f"{edge.target_id} | {_md_escape(edge.reason)} |"
            )
        lines.append("")

    lines.extend(
        [
            "## Exposure Timeline",
            "",
            "| Date (UTC) | Platform | Score | Engagement (L/C/R) | Author | Confidence | Title |",
            "| :--- | :--- | ---: | ---: | :--- | :--- | :--- |",
        ]
    )
    for m in report.mentions:
        dt = (m.published_at or "undated")[:19].replace("T", " ")
        p0_tag = " **[P0]**" if m.is_patient_zero else ""
        lines.append(
            f"| `{dt}` | `{m.platform}` | {m.exposure_score:.1f} | "
            f"{m.likes}/{m.comments}/{m.reposts} | `{_md_escape(m.author) or '-'}` | "
            f"`{m.confidence}` | [{_md_escape(m.title)[:80]}]({m.canonical_url}){p0_tag} |"
        )
    lines.append("")
    return "\n".join(lines)


def export_markdown(report: ScanReport, output_path: str | Path) -> Path:
    """Write Markdown report to disk."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_markdown_report(report), encoding="utf-8")
    return path

"""Main PyQt5 desktop window for ExposureTracer with real-time graph, timeline, and Watch Mode."""

from __future__ import annotations

import asyncio
import sys
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtGui import QColor, QIcon
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .. import __app_name__, __version__
from ..collectors.registry import build_default_registry
from ..config import TracerConfig, load_config
from ..engine import ScanEngine
from ..exporters import export_json, export_markdown
from ..html_report import export_html
from ..models import CollectorStatus, IndexCheckResult, Mention, ScanReport
from ..notifier import dispatch_alerts
from ..watch import AdaptiveWatchScheduler
from .graph_widget import LiveExposureGraphView
from .index_strip import IndexationStrip
from .settings_dialog import SettingsDialog
from .theme import DARK_STYLESHEET, PLATFORM_COLORS


class _ScanWorker(QThread):
    """Runs an async ScanEngine pass in a background thread, streaming live events to Qt."""

    event_emitted = pyqtSignal(str, object)
    failed = pyqtSignal(str)
    finished_ok = pyqtSignal(object)

    def __init__(
        self,
        config: TracerConfig,
        repo_input: str,
        include_sources: list[str],
        keywords: list[str] | None = None,
        use_cache: bool = True,
    ) -> None:
        super().__init__()
        self._config = config
        self._repo_input = repo_input
        self._include_sources = include_sources
        self._keywords = keywords or []
        self._use_cache = use_cache

    def run(self) -> None:
        try:
            engine = ScanEngine(self._config)
            report = asyncio.run(
                engine.scan(
                    repo_input=self._repo_input,
                    include_sources=self._include_sources,
                    keywords=self._keywords,
                    use_cache=self._use_cache,
                    save_to_store=True,
                    on_event=lambda ev, payload: self.event_emitted.emit(ev, payload),
                )
            )
            self.finished_ok.emit(report)
        except Exception as exc:
            self.failed.emit(str(exc))


class _WatchWorker(QThread):
    """Adaptive rate-limit-safe Watch Mode thread for the desktop GUI."""

    event_emitted = pyqtSignal(str, object)
    log_line = pyqtSignal(str)
    cycle_report = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(
        self,
        config: TracerConfig,
        repo_input: str,
        include_sources: list[str],
    ) -> None:
        super().__init__()
        self._config = config
        self._repo_input = repo_input
        self._include_sources = include_sources
        self._stop_flag = False

    def request_stop(self) -> None:
        self._stop_flag = True

    def run(self) -> None:
        try:
            asyncio.run(self._loop())
        except Exception as exc:
            self.failed.emit(str(exc))

    async def _loop(self) -> None:
        import httpx

        engine = ScanEngine(self._config)
        scheduler = AdaptiveWatchScheduler(self._include_sources, self._config)
        cycle = 0

        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=self._config.request_timeout,
            headers={"User-Agent": self._config.user_agent},
        ) as client:
            while not self._stop_flag:
                due = scheduler.due_collectors()
                if due:
                    cycle += 1
                    self.log_line.emit(f"[Watch #{cycle}] Polling due collectors: {', '.join(due)}")
                    report = await engine.scan(
                        repo_input=self._repo_input,
                        include_sources=due,
                        use_cache=True,
                        save_to_store=True,
                        client=client,
                        on_event=lambda ev, payload: self.event_emitted.emit(ev, payload),
                    )
                    delays = scheduler.update_from_statuses(report.collector_statuses)
                    new_ids = set(report.diff.new_mention_ids)
                    new_mentions = [m for m in report.mentions if m.canonical_url in new_ids]

                    if new_mentions and report.diff.previous_scan_at is not None:
                        res = await dispatch_alerts(self._config, report.target, new_mentions, client)
                        self.log_line.emit(
                            f"[Watch #{cycle}] +{len(new_mentions)} new mention(s). Alerts: {res or 'none configured'}"
                        )
                    else:
                        self.log_line.emit(
                            f"[Watch #{cycle}] Active mentions: {len(report.mentions)} "
                            f"(new: {len(new_mentions)})."
                        )

                    cd_txt = ", ".join(f"{k}:{v // 60}m" for k, v in sorted(delays.items()))
                    self.log_line.emit(f"[Watch #{cycle}] Next cooldowns -> {cd_txt}")
                    self.cycle_report.emit(report)

                wait_s = min(int(scheduler.seconds_until_next_due()), 300)
                for _ in range(max(1, wait_s)):
                    if self._stop_flag:
                        break
                    await asyncio.sleep(1.0)


def _find_icon_path() -> Path | None:
    candidates: list[Path] = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "assets" / "logo.png")
    root = Path(__file__).resolve().parents[2]
    candidates.append(root / "assets" / "logo.png")
    candidates.append(root / "assets" / "exposuretracer.ico")
    for p in candidates:
        if p.is_file():
            return p
    return None


class ExposureTracerWindow(QMainWindow):
    """Main desktop GUI window."""

    def __init__(self, initial_repo: str = "", config: TracerConfig | None = None) -> None:
        super().__init__()
        self.config = config or load_config()
        self.registry = build_default_registry(self.config.plugin_dir)
        self.current_report: ScanReport | None = None
        self._live_mentions: dict[str, Mention] = {}
        self._worker: _ScanWorker | None = None
        self._watch_worker: _WatchWorker | None = None

        self.setWindowTitle(f"{__app_name__} v{__version__} — Live GitHub Exposure Graph")
        self.resize(1360, 840)
        icon_path = _find_icon_path()
        if icon_path:
            self.setWindowIcon(QIcon(str(icon_path)))

        self._collector_checks: dict[str, QCheckBox] = {}
        self._collector_pills: dict[str, QLabel] = {}
        self._kpi_values: dict[str, tuple[QLabel, QLabel]] = {}

        self._build_ui()
        if initial_repo:
            self.ed_repo.setText(initial_repo)

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(14, 12, 14, 10)
        main_layout.setSpacing(10)

        # 1. Top Command Bar
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_lay = QHBoxLayout(top_bar)
        top_lay.setContentsMargins(12, 9, 12, 9)
        top_lay.setSpacing(8)

        title_lbl = QLabel("ExposureTracer")
        title_lbl.setStyleSheet("font-size: 16px; font-weight: 700; color: #38bdf8; padding-right: 6px;")
        top_lay.addWidget(title_lbl)

        self.ed_repo = QLineEdit()
        self.ed_repo.setPlaceholderText("GitHub URL or owner/repo (e.g. ParityLock/VoidBox)")
        self.ed_repo.returnPressed.connect(self.start_scan)
        top_lay.addWidget(self.ed_repo, stretch=2)

        self.ed_keywords = QLineEdit()
        self.ed_keywords.setPlaceholderText("Optional keywords (comma-separated)")
        self.ed_keywords.setToolTip(
            "Extra exact keywords to search alongside owner/repo (e.g. 'VoidBox sandbox, ClickFix')"
        )
        self.ed_keywords.returnPressed.connect(self.start_scan)
        top_lay.addWidget(self.ed_keywords, stretch=1)

        self.btn_scan = QPushButton("Trace Exposure")
        self.btn_scan.setObjectName("PrimaryBtn")
        self.btn_scan.clicked.connect(self.start_scan)
        top_lay.addWidget(self.btn_scan)

        self.btn_watch = QPushButton("Watch Mode")
        self.btn_watch.setObjectName("WatchBtn")
        self.btn_watch.clicked.connect(self.start_watch)
        top_lay.addWidget(self.btn_watch)

        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setObjectName("DangerBtn")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_active_job)
        top_lay.addWidget(self.btn_stop)

        self.btn_export = QPushButton("Export")
        export_menu = QMenu(self)
        export_menu.addAction("Export Interactive HTML Graph...", lambda: self._export("html"))
        export_menu.addAction("Export Markdown Report...", lambda: self._export("md"))
        export_menu.addAction("Export JSON Dataset...", lambda: self._export("json"))
        export_menu.addSeparator()
        export_menu.addAction("Export All to Folder...", lambda: self._export("all"))
        self.btn_export.setMenu(export_menu)
        self.btn_export.setEnabled(False)
        top_lay.addWidget(self.btn_export)

        self.btn_settings = QPushButton("API Keys / Settings")
        self.btn_settings.clicked.connect(self._open_settings)
        top_lay.addWidget(self.btn_settings)

        main_layout.addWidget(top_bar)

        # 1.5 Pre-Scan Search Engine Indexation Strip (animated vector spinner -> green check / red cross)
        self.index_strip = IndexationStrip(self)
        main_layout.addWidget(self.index_strip)

        # 2. Collector Strip (toggle + real-time telemetry pills)
        col_frame = QFrame()
        col_frame.setObjectName("CollectorStrip")
        col_lay = QHBoxLayout(col_frame)
        col_lay.setContentsMargins(10, 6, 10, 6)
        col_lay.setSpacing(10)

        src_lbl = QLabel("Sources:")
        src_lbl.setStyleSheet("color: #94a3b8; font-weight: 600; font-size: 12px;")
        col_lay.addWidget(src_lbl)

        for col in self.registry.all():
            holder = QHBoxLayout()
            holder.setSpacing(4)
            chk = QCheckBox(col.name)
            chk.setChecked(True)
            chk.setToolTip(col.description)
            pill = QLabel("idle")
            pill.setStyleSheet(
                "font-size: 10px; padding: 1px 6px; border-radius: 8px; "
                "background: #11192a; color: #64748b;"
            )
            self._collector_checks[col.name] = chk
            self._collector_pills[col.name] = pill
            holder.addWidget(chk)
            holder.addWidget(pill)
            col_lay.addLayout(holder)

        col_lay.addStretch(1)
        main_layout.addWidget(col_frame)

        # 3. KPI Cards
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        for key, label in (
            ("mentions", "Verified Mentions"),
            ("exposure", "Total Exposure Score"),
            ("p0", "Patient Zero"),
            ("chains", "Repost Chains & Clusters"),
            ("stars", "GitHub Stars & Spikes"),
        ):
            card = QFrame()
            card.setObjectName("KpiCard")
            c_lay = QVBoxLayout(card)
            c_lay.setContentsMargins(12, 8, 12, 8)
            c_lay.setSpacing(2)
            lbl_top = QLabel(label.upper())
            lbl_top.setStyleSheet("color: #94a3b8; font-size: 10px; font-weight: 700; letter-spacing: 0.6px;")
            lbl_val = QLabel("0" if key != "p0" else "—")
            lbl_val.setStyleSheet("color: #f8fafc; font-size: 20px; font-weight: 700;")
            lbl_sub = QLabel("Ready to trace")
            lbl_sub.setStyleSheet("color: #64748b; font-size: 11px;")
            c_lay.addWidget(lbl_top)
            c_lay.addWidget(lbl_val)
            c_lay.addWidget(lbl_sub)
            kpi_row.addWidget(card, stretch=1)
            self._kpi_values[key] = (lbl_val, lbl_sub)

        main_layout.addLayout(kpi_row)

        # 4. Main Splitter: Tabs (left) + Persistent Node Inspector (right)
        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(6)

        self.tabs = QTabWidget()

        # Tab 1: Live Spread Graph
        graph_tab = QWidget()
        gt_lay = QVBoxLayout(graph_tab)
        gt_lay.setContentsMargins(8, 8, 8, 8)
        gt_lay.setSpacing(6)

        g_ctrl = QHBoxLayout()
        btn_reset = QPushButton("Reset View")
        btn_reset.clicked.connect(lambda: self.graph_view.reset_view())
        btn_settle = QPushButton("Re-settle Physics")
        btn_settle.clicked.connect(lambda: self.graph_view.resettle())
        self.chk_cascades = QCheckBox("Show probable cascade edges")
        self.chk_cascades.setChecked(True)
        self.chk_cascades.toggled.connect(lambda v: self.graph_view.set_show_cascades(v))
        btn_focus_p0 = QPushButton("Focus Patient Zero")
        btn_focus_p0.clicked.connect(self._focus_patient_zero)

        g_ctrl.addWidget(btn_reset)
        g_ctrl.addWidget(btn_settle)
        g_ctrl.addWidget(btn_focus_p0)
        g_ctrl.addWidget(self.chk_cascades)
        g_ctrl.addStretch(1)
        legend_lbl = QLabel(
            "Edges: [Green] Direct Citation  [Cyan] Crosspost  [Purple] Text Echo  [Dashed] Probable Cascade"
        )
        legend_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")
        g_ctrl.addWidget(legend_lbl)
        gt_lay.addLayout(g_ctrl)

        self.graph_view = LiveExposureGraphView(self)
        self.graph_view.mention_selected.connect(self._show_inspector)
        gt_lay.addWidget(self.graph_view, stretch=1)
        self.tabs.addTab(graph_tab, "Live Spread Graph")

        # Tab 2: Timeline & Mentions
        tl_tab = QWidget()
        tl_lay = QVBoxLayout(tl_tab)
        tl_lay.setContentsMargins(8, 8, 8, 8)
        tl_lay.setSpacing(8)

        filter_bar = QHBoxLayout()
        self.ed_filter = QLineEdit()
        self.ed_filter.setPlaceholderText("Filter mentions by title, author, snippet, or URL...")
        self.ed_filter.textChanged.connect(self._refresh_mentions_table)
        self.cb_platform = QComboBox()
        self.cb_platform.addItem("All platforms", "")
        self.cb_platform.currentIndexChanged.connect(self._refresh_mentions_table)
        filter_bar.addWidget(self.ed_filter, stretch=1)
        filter_bar.addWidget(self.cb_platform)
        tl_lay.addLayout(filter_bar)

        self.tbl_mentions = QTableWidget(0, 7)
        self.tbl_mentions.setHorizontalHeaderLabels(
            ["Date (UTC)", "Platform", "Score", "Eng (L/C/R)", "Author", "Conf", "Title & URL"]
        )
        self.tbl_mentions.setAlternatingRowColors(True)
        self.tbl_mentions.setSelectionBehavior(QTableWidget.SelectRows)
        self.tbl_mentions.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl_mentions.horizontalHeader().setStretchLastSection(True)
        self.tbl_mentions.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tbl_mentions.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tbl_mentions.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.tbl_mentions.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.tbl_mentions.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.tbl_mentions.itemSelectionChanged.connect(self._on_table_select)
        self.tbl_mentions.itemDoubleClicked.connect(self._on_table_double_click)
        tl_lay.addWidget(self.tbl_mentions, stretch=1)
        self.tabs.addTab(tl_tab, "Timeline && Mentions")

        # Tab 3: Traffic Sources, Star Spikes & Clusters
        ins_tab = QWidget()
        ins_lay = QVBoxLayout(ins_tab)
        ins_lay.setContentsMargins(10, 10, 10, 10)
        ins_lay.setSpacing(10)

        lbl_tr = QLabel("Likely Traffic Sources")
        lbl_tr.setStyleSheet("font-weight: 700; color: #38bdf8;")
        ins_lay.addWidget(lbl_tr)
        self.tbl_traffic = QTableWidget(0, 5)
        self.tbl_traffic.setHorizontalHeaderLabels(
            ["Platform", "Mentions", "Exposure Score", "Traffic Share", "GH Referrer Uniques"]
        )
        self.tbl_traffic.horizontalHeader().setStretchLastSection(True)
        self.tbl_traffic.setEditTriggers(QTableWidget.NoEditTriggers)
        ins_lay.addWidget(self.tbl_traffic, stretch=1)

        lbl_sp = QLabel("Correlated GitHub Star Spikes & Duplicate Clusters")
        lbl_sp.setStyleSheet("font-weight: 700; color: #f59e0b;")
        ins_lay.addWidget(lbl_sp)
        self.tbl_spikes = QTableWidget(0, 4)
        self.tbl_spikes.setHorizontalHeaderLabels(
            ["Type / Date", "Magnitude", "Score / Similarity", "Details / Correlated Origin"]
        )
        self.tbl_spikes.horizontalHeader().setStretchLastSection(True)
        self.tbl_spikes.setEditTriggers(QTableWidget.NoEditTriggers)
        ins_lay.addWidget(self.tbl_spikes, stretch=1)
        self.tabs.addTab(ins_tab, "Traffic && Star Spikes")

        # Tab 4: Live Activity Log
        log_tab = QWidget()
        log_lay = QVBoxLayout(log_tab)
        log_lay.setContentsMargins(8, 8, 8, 8)
        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
        log_lay.addWidget(self.txt_log)
        self.tabs.addTab(log_tab, "Live Feed")

        splitter.addWidget(self.tabs)

        # Persistent Right-Hand Node Inspector
        insp_frame = QFrame()
        insp_frame.setObjectName("InspectorPanel")
        insp_lay = QVBoxLayout(insp_frame)
        insp_lay.setContentsMargins(12, 10, 12, 10)
        insp_lay.setSpacing(8)

        insp_head = QLabel("NODE INSPECTOR")
        insp_head.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700; letter-spacing: 0.8px;")
        insp_lay.addWidget(insp_head)

        self.inspector_browser = QTextBrowser()
        self.inspector_browser.setOpenExternalLinks(True)
        self.inspector_browser.setStyleSheet("background: transparent; border: none;")
        self.inspector_browser.setHtml(
            "<p style='color:#94a3b8'>Enter any GitHub repo above and click <b>Trace Exposure</b>. "
            "Mentions will stream onto the radar graph in real time as each platform responds.</p>"
            "<p style='color:#64748b'>Click any node on the graph or row in the timeline to inspect "
            "engagement, confidence signals, resolved shortlinks, and repost chain connections.</p>"
        )
        insp_lay.addWidget(self.inspector_browser, stretch=1)

        splitter.addWidget(insp_frame)
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([980, 340])
        main_layout.addWidget(splitter, stretch=1)

        # Status Bar
        self.statusBar().showMessage("Ready. Enter a GitHub repository to trace live exposure.")

    def _selected_sources(self) -> list[str]:
        chosen = [name for name, chk in self._collector_checks.items() if chk.isChecked()]
        return chosen or list(self._collector_checks.keys())

    def _append_log(self, text: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.txt_log.appendPlainText(f"[{stamp}] {text}")

    def _set_collector_pill(self, name: str, text: str, bg: str, fg: str) -> None:
        pill = self._collector_pills.get(name)
        if pill:
            pill.setText(text)
            pill.setStyleSheet(
                f"font-size: 10px; padding: 1px 6px; border-radius: 8px; "
                f"background: {bg}; color: {fg}; font-weight: 600;"
            )

    def _set_busy_ui(self, busy: bool, watching: bool = False) -> None:
        self.btn_scan.setEnabled(not busy)
        self.btn_watch.setEnabled(not busy)
        self.btn_stop.setEnabled(busy)
        self.ed_repo.setEnabled(not busy)
        self.graph_view.set_scanning(busy and not watching)

    def start_scan(self) -> None:
        repo = self.ed_repo.text().strip()
        if not repo:
            QMessageBox.information(self, "ExposureTracer", "Enter a GitHub URL or 'owner/repo' first.")
            return
        if self._worker and self._worker.isRunning():
            return

        self._live_mentions.clear()
        self.current_report = None
        self.btn_export.setEnabled(False)
        self.graph_view.clear_graph()
        self.tbl_mentions.setRowCount(0)
        if self.config.check_indexation:
            self.index_strip.reset_checking()
        else:
            self.index_strip.reset_idle()
        for name in self._collector_pills:
            self._set_collector_pill(name, "queued", "#11192a", "#64748b")

        sources = self._selected_sources()
        keywords = [k.strip() for k in self.ed_keywords.text().split(",") if k.strip()]
        kw_note = f" | keywords={keywords}" if keywords else ""
        self._append_log(f"Starting live scan for '{repo}' across {len(sources)} source(s){kw_note}...")
        self.statusBar().showMessage(f"Tracing {repo}...")
        self._set_busy_ui(True, watching=False)

        self._worker = _ScanWorker(self.config, repo, sources, keywords=keywords, use_cache=True)
        self._worker.event_emitted.connect(self._on_engine_event)
        self._worker.finished_ok.connect(self._on_scan_finished)
        self._worker.failed.connect(self._on_scan_failed)
        self._worker.start()

    def start_watch(self) -> None:
        repo = self.ed_repo.text().strip()
        if not repo:
            QMessageBox.information(self, "ExposureTracer", "Enter a GitHub URL or 'owner/repo' first.")
            return
        if self._watch_worker and self._watch_worker.isRunning():
            return

        self._live_mentions.clear()
        self.graph_view.clear_graph()
        sources = self._selected_sources()
        self._append_log(f"Starting Adaptive Watch Mode for '{repo}'...")
        self.statusBar().showMessage(f"Watch Mode active for {repo} (rate-limit-safe adaptive cooldowns)")
        self._set_busy_ui(True, watching=True)

        self._watch_worker = _WatchWorker(self.config, repo, sources)
        self._watch_worker.event_emitted.connect(self._on_engine_event)
        self._watch_worker.log_line.connect(self._append_log)
        self._watch_worker.cycle_report.connect(self._apply_report_to_ui)
        self._watch_worker.failed.connect(self._on_scan_failed)
        self._watch_worker.finished.connect(lambda: self._set_busy_ui(False))
        self._watch_worker.start()

    def stop_active_job(self) -> None:
        if self._watch_worker and self._watch_worker.isRunning():
            self._watch_worker.request_stop()
            self._append_log("Stopping Watch Mode...")
            self.statusBar().showMessage("Stopping Watch Mode...")
        if self._worker and self._worker.isRunning():
            self._worker.terminate()
            self._worker.wait(1000)
            self._set_busy_ui(False)
            self._append_log("Scan cancelled by user.")
            self.statusBar().showMessage("Scan cancelled.")

    def _on_engine_event(self, event: str, payload: dict[str, Any]) -> None:
        if event == "phase":
            msg = str(payload.get("message") or "")
            self.statusBar().showMessage(msg)
            self._append_log(msg)
        elif event == "target_ready":
            target = payload["target"]
            self.graph_view.set_target_hub(target)
            val_lbl, sub_lbl = self._kpi_values["stars"]
            val_lbl.setText(str(target.stars))
            sub_lbl.setText(f"Forks: {target.forks} | {target.language or 'GitHub'}")
            self._append_log(f"Target resolved: {target.full_name} ({target.stars} stars)")
        elif event == "index_check_start":
            eng = str(payload.get("engine") or "")
            self.index_strip.set_engine_checking(eng)
        elif event == "index_check_done":
            res: IndexCheckResult = payload["result"]
            self.index_strip.set_engine_result(res)
            self._append_log(
                f"[Index:{res.label}] {res.status} ({res.duration_ms} ms) — {res.detail}"
            )
        elif event == "collector_start":
            name = str(payload.get("name") or "")
            self._set_collector_pill(name, "scanning", "#0c4a6e", "#38bdf8")
            self.graph_view.set_scanning(True)
        elif event == "collector_done":
            st: CollectorStatus = payload["status"]
            mentions: list[Mention] = payload.get("mentions") or []
            if st.skipped:
                self._set_collector_pill(st.name, "skip", "#11192a", "#475569")
            elif st.rate_limited:
                self._set_collector_pill(st.name, f"{st.found} (429)", "#451a03", "#fbbf24")
            elif not st.ok:
                self._set_collector_pill(st.name, "err", "#4c0519", "#fb7185")
            else:
                bg = "#052e16" if st.found > 0 else "#11192a"
                fg = "#4ade80" if st.found > 0 else "#94a3b8"
                self._set_collector_pill(st.name, f"+{st.found}", bg, fg)

            if mentions:
                for m in mentions:
                    self._live_mentions[m.canonical_url] = m
                added = self.graph_view.add_live_mentions(mentions)
                if added:
                    self._append_log(
                        f"[{st.name}] Streamed {added} live mention(s) onto graph ({st.duration_ms} ms)"
                    )
                self._update_live_kpis()
                self._refresh_mentions_table()

    def _on_scan_finished(self, report: ScanReport) -> None:
        self._set_busy_ui(False)
        self._apply_report_to_ui(report)
        self.statusBar().showMessage(
            f"Done: {len(report.mentions)} verified mention(s) across "
            f"{len({m.platform for m in report.mentions})} platform(s)."
        )
        self._append_log(
            f"Scan complete: {len(report.mentions)} verified mentions, "
            f"{len(report.edges)} repost edges, {len(report.clusters)} clusters."
        )

    def _on_scan_failed(self, err: str) -> None:
        self._set_busy_ui(False)
        self._append_log(f"ERROR: {err}")
        self.statusBar().showMessage(f"Error: {err}")
        QMessageBox.warning(self, "ExposureTracer Error", err)

    def _update_live_kpis(self) -> None:
        mentions = list(self._live_mentions.values())
        m_val, m_sub = self._kpi_values["mentions"]
        m_val.setText(str(len(mentions)))
        m_sub.setText(f"Across {len({m.platform for m in mentions})} platform(s) (streaming...)")

        e_val, e_sub = self._kpi_values["exposure"]
        e_val.setText(f"{sum(m.exposure_score for m in mentions):.1f}")
        e_sub.setText("Live preview score")

    def _apply_report_to_ui(self, report: ScanReport) -> None:
        self.current_report = report
        self.btn_export.setEnabled(True)
        self._live_mentions = {m.canonical_url: m for m in report.mentions}

        # Update KPI cards
        m_val, m_sub = self._kpi_values["mentions"]
        m_val.setText(str(len(report.mentions)))
        delta_txt = (
            f" | +{len(report.diff.new_mention_ids)} new"
            if report.diff.previous_scan_at
            else ""
        )
        m_sub.setText(f"Filtered noise: {report.rejected_count}{delta_txt}")

        e_val, e_sub = self._kpi_values["exposure"]
        e_val.setText(f"{sum(m.exposure_score for m in report.mentions):.1f}")
        e_sub.setText(f"Across {len({m.platform for m in report.mentions})} platform(s)")

        p_val, p_sub = self._kpi_values["p0"]
        if report.patient_zero:
            pz = report.patient_zero
            p_val.setText(pz.platform.upper())
            kind = "self-post" if pz.is_author_self_post else "organic"
            p_sub.setText(f"{(pz.published_at or 'undated')[:16]} · {pz.author or 'unknown'} ({kind})")
        else:
            p_val.setText("N/A")
            p_sub.setText("No mentions yet")

        c_val, c_sub = self._kpi_values["chains"]
        c_val.setText(str(len(report.edges)))
        c_sub.setText(f"Duplicate clusters: {len(report.clusters)}")

        s_val, s_sub = self._kpi_values["stars"]
        s_val.setText(str(report.target.stars))
        s_sub.setText(f"Correlated star spikes: {len(report.star_spikes)}")

        # Update Platform filter dropdown
        current_plat = self.cb_platform.currentData() or ""
        self.cb_platform.blockSignals(True)
        self.cb_platform.clear()
        self.cb_platform.addItem("All platforms", "")
        for plat in sorted({m.platform for m in report.mentions}):
            self.cb_platform.addItem(plat, plat)
        idx = self.cb_platform.findData(current_plat)
        if idx >= 0:
            self.cb_platform.setCurrentIndex(idx)
        self.cb_platform.blockSignals(False)

        # Update Graph, Mentions Table, Traffic & Spikes
        if report.indexation:
            self.index_strip.apply_results(report.indexation)
        self.graph_view.set_scanning(False)
        self.graph_view.apply_final_report(report)
        self._refresh_mentions_table()
        self._refresh_traffic_and_spikes(report)
        if report.patient_zero:
            self._show_inspector(report.patient_zero)

    def _refresh_mentions_table(self) -> None:
        query = self.ed_filter.text().strip().lower()
        plat_filter = self.cb_platform.currentData() or ""
        mentions = (
            list(self.current_report.mentions)
            if self.current_report is not None
            else list(self._live_mentions.values())
        )

        rows: list[Mention] = []
        for m in mentions:
            if plat_filter and m.platform != plat_filter:
                continue
            hay = f"{m.title} {m.snippet} {m.author} {m.canonical_url}".lower()
            if query and query not in hay:
                continue
            rows.append(m)

        self.tbl_mentions.setRowCount(len(rows))
        for r, m in enumerate(rows):
            dt_str = (m.published_at or "undated")[:16].replace("T", " ")
            title_prefix = "[P0] " if m.is_patient_zero else ""
            if m.cluster_id:
                title_prefix += f"[{m.cluster_id}] "

            it_dt = QTableWidgetItem(dt_str)
            it_dt.setData(Qt.UserRole, m.canonical_url)

            it_plat = QTableWidgetItem(m.platform)
            it_plat.setForeground(QColor(PLATFORM_COLORS.get(m.platform, "#cbd5e1")))

            it_score = QTableWidgetItem(f"{m.exposure_score:.1f}")
            it_score.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            it_score.setForeground(QColor("#fbbf24"))

            eng = f"{m.likes}/{m.comments}/{m.reposts}"
            if m.views:
                eng += f" ({m.views}v)"
            it_eng = QTableWidgetItem(eng)
            it_eng.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

            it_auth = QTableWidgetItem(m.author or "-")
            it_conf = QTableWidgetItem(m.confidence)
            it_title = QTableWidgetItem(f"{title_prefix}{m.title} — {m.canonical_url}")

            for col_idx, item in enumerate((it_dt, it_plat, it_score, it_eng, it_auth, it_conf, it_title)):
                self.tbl_mentions.setItem(r, col_idx, item)

    def _refresh_traffic_and_spikes(self, report: ScanReport) -> None:
        self.tbl_traffic.setRowCount(len(report.traffic_sources))
        for r, ts in enumerate(report.traffic_sources):
            it_p = QTableWidgetItem(ts.platform)
            it_p.setForeground(QColor(PLATFORM_COLORS.get(ts.platform, "#e2e8f0")))
            self.tbl_traffic.setItem(r, 0, it_p)
            self.tbl_traffic.setItem(r, 1, QTableWidgetItem(str(ts.mention_count)))
            self.tbl_traffic.setItem(r, 2, QTableWidgetItem(f"{ts.total_exposure:.1f}"))

            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(max(1, int(round(ts.share_percent))))
            bar.setFormat(f"{ts.share_percent:.1f}%")
            self.tbl_traffic.setCellWidget(r, 3, bar)

            gh_txt = str(ts.github_referrer_uniques) if ts.github_referrer_uniques else "-"
            self.tbl_traffic.setItem(r, 4, QTableWidgetItem(gh_txt))

        combined_rows = len(report.star_spikes) + len(report.clusters)
        self.tbl_spikes.setRowCount(combined_rows)
        row_idx = 0
        for sp in report.star_spikes:
            self.tbl_spikes.setItem(row_idx, 0, QTableWidgetItem(f"Star Spike · {sp.date}"))
            self.tbl_spikes.setItem(row_idx, 1, QTableWidgetItem(f"+{sp.stars_gained} stars"))
            self.tbl_spikes.setItem(row_idx, 2, QTableWidgetItem(f"z={sp.z_score:.2f}"))
            drivers = ", ".join(sp.correlated_mention_ids[:2]) or "No mention matched in window"
            self.tbl_spikes.setItem(row_idx, 3, QTableWidgetItem(drivers))
            row_idx += 1
        for cl in report.clusters:
            self.tbl_spikes.setItem(row_idx, 0, QTableWidgetItem(f"Cluster · {cl.cluster_id}"))
            self.tbl_spikes.setItem(row_idx, 1, QTableWidgetItem(f"{len(cl.member_ids)} posts"))
            self.tbl_spikes.setItem(row_idx, 2, QTableWidgetItem(f"sim={cl.similarity_avg:.2f}"))
            self.tbl_spikes.setItem(
                row_idx,
                3,
                QTableWidgetItem(f"[{', '.join(cl.platforms)}] {cl.representative_title[:70]}"),
            )
            row_idx += 1

    def _on_table_select(self) -> None:
        items = self.tbl_mentions.selectedItems()
        if not items:
            return
        row = items[0].row()
        first = self.tbl_mentions.item(row, 0)
        if not first:
            return
        url = first.data(Qt.UserRole)
        m = self._live_mentions.get(url)
        if m:
            self._show_inspector(m)

    def _on_table_double_click(self, item: QTableWidgetItem) -> None:
        first = self.tbl_mentions.item(item.row(), 0)
        if first:
            url = first.data(Qt.UserRole)
            if url:
                webbrowser.open(str(url))

    def _focus_patient_zero(self) -> None:
        if self.current_report and self.current_report.patient_zero:
            self.graph_view.focus_mention(self.current_report.patient_zero.canonical_url)

    def _show_inspector(self, m: Mention) -> None:
        def esc(s: str) -> str:
            return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

        plat_col = PLATFORM_COLORS.get(m.platform, "#94a3b8")
        p0_html = (
            "<span style='background:#451a03;color:#fbbf24;padding:2px 7px;border-radius:8px;"
            "font-weight:700;font-size:11px;'>PATIENT ZERO</span> "
            if m.is_patient_zero
            else ""
        )
        cl_html = (
            f" <span style='background:#1e1b4b;color:#c084fc;padding:2px 7px;border-radius:8px;"
            f"font-size:11px;'>{esc(m.cluster_id)}</span>"
            if m.cluster_id
            else ""
        )
        links = [*m.outbound_links, *m.resolved_links][:6]
        links_html = "".join(
            f"<div style='font-size:11px;margin-top:2px;'><a style='color:#38bdf8' href='{esc(u)}'>{esc(u)}</a></div>"
            for u in links
        )
        edges_in = 0
        edges_out = 0
        if self.current_report:
            edges_in = sum(1 for e in self.current_report.edges if e.target_id == m.canonical_url)
            edges_out = sum(1 for e in self.current_report.edges if e.source_id == m.canonical_url)

        html = f"""
        <div style='margin-bottom:8px;'>
          {p0_html}
          <span style='background:#11192a;color:{plat_col};padding:2px 8px;border-radius:8px;font-weight:700;font-size:11px;'>
            {esc(m.platform.upper())}
          </span>
          <span style='background:#0f172a;color:#94a3b8;padding:2px 7px;border-radius:8px;font-size:11px;'>
            {esc(m.confidence)}
          </span>
          {cl_html}
        </div>
        <h3 style='margin:6px 0;color:#f8fafc;font-size:14px;'>{esc(m.title)}</h3>
        <div style='margin-bottom:10px;'>
          <a style='color:#38bdf8;font-weight:600;' href='{esc(m.canonical_url)}'>Open Original Source</a>
        </div>
        <div style='color:#94a3b8;font-size:11px;margin-top:8px;'><b>PUBLISHED (UTC)</b></div>
        <div>{esc(m.published_at or "undated")}</div>
        <div style='color:#94a3b8;font-size:11px;margin-top:8px;'><b>AUTHOR</b></div>
        <div>{esc(m.author or "unknown")} {'(Repo Owner)' if m.is_author_self_post else ''}</div>
        <div style='color:#94a3b8;font-size:11px;margin-top:8px;'><b>EXPOSURE &amp; ENGAGEMENT</b></div>
        <div>Score: <b style='color:#fbbf24'>{m.exposure_score:.1f}</b> | Likes: {m.likes} | Comments: {m.comments} | Reposts: {m.reposts}{f' | Views: {m.views}' if m.views else ''}</div>
        <div style='color:#94a3b8;font-size:11px;margin-top:8px;'><b>SNIPPET</b></div>
        <div style='color:#cbd5e1;font-size:12px;'>{esc(m.snippet or "(no snippet)")}</div>
        <div style='color:#94a3b8;font-size:11px;margin-top:8px;'><b>CONFIDENCE SIGNALS</b></div>
        <div style='font-size:12px;'>{esc(", ".join(m.confidence_reasons) or "-")}</div>
        <div style='color:#94a3b8;font-size:11px;margin-top:8px;'><b>PROPAGATION GRAPH</b></div>
        <div style='font-size:12px;'>Incoming links: {edges_in} | Outgoing reposts: {edges_out}</div>
        {f"<div style='color:#94a3b8;font-size:11px;margin-top:8px;'><b>EXTRACTED / UNSHORTENED LINKS</b></div>{links_html}" if links_html else ""}
        """
        self.inspector_browser.setHtml(html)

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.config, parent=self)
        if dlg.exec_() == SettingsDialog.Accepted:
            self._append_log("Saved updated API keys & settings to config.json.")
            self.statusBar().showMessage("Settings saved.")

    def _export(self, fmt: str) -> None:
        if not self.current_report:
            return
        slug = self.current_report.target.full_name.replace("/", "_")
        if fmt == "all":
            folder = QFileDialog.getExistingDirectory(self, "Choose Export Folder")
            if not folder:
                return
            out = Path(folder)
            export_json(self.current_report, out / f"{slug}_report.json")
            export_markdown(self.current_report, out / f"{slug}_report.md")
            h = export_html(self.current_report, out / f"{slug}_graph.html")
            self._append_log(f"Exported JSON, Markdown, and HTML graph to {out}")
            webbrowser.open(h.as_uri())
            return

        ext_map = {
            "html": ("HTML Report (*.html)", f"{slug}_graph.html", export_html),
            "md": ("Markdown Report (*.md)", f"{slug}_report.md", export_markdown),
            "json": ("JSON Report (*.json)", f"{slug}_report.json", export_json),
        }
        flt, default_name, fn = ext_map[fmt]
        path_str, _ = QFileDialog.getSaveFileName(self, "Save Report", default_name, flt)
        if not path_str:
            return
        saved = fn(self.current_report, Path(path_str))
        self._append_log(f"Exported {fmt.upper()} report: {saved}")
        if fmt == "html":
            webbrowser.open(saved.as_uri())


def launch_gui(initial_repo: str = "", config: TracerConfig | None = None) -> int:
    """Launch the ExposureTracer PyQt5 desktop application."""
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    app.setStyleSheet(DARK_STYLESHEET)

    win = ExposureTracerWindow(initial_repo=initial_repo, config=config)
    win.show()
    return app.exec_()

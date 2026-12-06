"""Dark OLED developer theme and platform color palette for ExposureTracer GUI."""

from __future__ import annotations

PLATFORM_COLORS: dict[str, str] = {
    "hackernews": "#ff6600",
    "reddit": "#ff4500",
    "x": "#e2e8f0",
    "linkedin": "#0a66c2",
    "bluesky": "#38bdf8",
    "github": "#a855f7",
    "devto": "#22c55e",
    "lobsters": "#ef4444",
    "telegram": "#06b6d4",
    "facebook": "#1877f2",
    "youtube": "#f43f5e",
    "medium": "#94a3b8",
    "substack": "#fb923c",
    "habr": "#60a5fa",
    "rss": "#eab308",
    "web": "#64748b",
}

EDGE_COLORS: dict[str, str] = {
    "direct_citation": "#22c55e",
    "crosspost": "#38bdf8",
    "text_echo": "#a855f7",
    "probable_cascade": "#475569",
    "discovery": "#1e3a5f",
}

DARK_STYLESHEET = """
QMainWindow, QDialog, QWidget {
    background-color: #070b12;
    color: #e2e8f0;
    font-family: "Segoe UI", system-ui, sans-serif;
    font-size: 13px;
}
QFrame#TopBar, QFrame#CollectorStrip, QFrame#KpiCard, QFrame#InspectorPanel {
    background-color: #0d1320;
    border: 1px solid #1e293b;
    border-radius: 10px;
}
QLineEdit, QComboBox, QSpinBox, QTextEdit, QPlainTextEdit {
    background-color: #0a0f1a;
    color: #e2e8f0;
    border: 1px solid #1e293b;
    border-radius: 7px;
    padding: 6px 10px;
    selection-background-color: #0284c7;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid #38bdf8;
}
QPushButton {
    background-color: #121a2b;
    color: #e2e8f0;
    border: 1px solid #263449;
    border-radius: 7px;
    padding: 6px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #182338;
    border-color: #38bdf8;
}
QPushButton:disabled {
    color: #475569;
    border-color: #161f2e;
    background-color: #0b101b;
}
QPushButton#PrimaryBtn {
    background-color: #0284c7;
    border-color: #38bdf8;
    color: #ffffff;
}
QPushButton#PrimaryBtn:hover {
    background-color: #0369a1;
}
QPushButton#WatchBtn {
    background-color: #14532d;
    border-color: #22c55e;
    color: #dcfce7;
}
QPushButton#WatchBtn:hover {
    background-color: #166534;
}
QPushButton#DangerBtn {
    background-color: #4c0519;
    border-color: #f43f5e;
    color: #ffe4e6;
}
QPushButton#DangerBtn:hover {
    background-color: #881337;
}
QTabWidget::pane {
    border: 1px solid #1e293b;
    border-radius: 10px;
    background-color: #0d1320;
    top: -1px;
}
QTabBar::tab {
    background-color: #0a0f1a;
    color: #94a3b8;
    border: 1px solid #1e293b;
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    padding: 7px 16px;
    margin-right: 4px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #0d1320;
    color: #38bdf8;
    border-color: #38bdf8;
}
QTableWidget {
    background-color: #0a0f1a;
    alternate-background-color: #0d1423;
    gridline-color: #162032;
    border: none;
    selection-background-color: #0c4a6e;
    selection-color: #f8fafc;
}
QHeaderView::section {
    background-color: #11192a;
    color: #94a3b8;
    border: none;
    border-bottom: 1px solid #1e293b;
    padding: 7px 8px;
    font-size: 11px;
    font-weight: 700;
    text-transform: uppercase;
}
QCheckBox {
    spacing: 6px;
    color: #cbd5e1;
}
QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid #334155;
    background-color: #0a0f1a;
}
QCheckBox::indicator:checked {
    background-color: #0284c7;
    border-color: #38bdf8;
}
QScrollBar:vertical {
    background: #070b12;
    width: 9px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #1e293b;
    border-radius: 4px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: #334155;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QMenu {
    background-color: #0d1320;
    border: 1px solid #1e293b;
    padding: 4px;
}
QMenu::item {
    padding: 6px 18px;
    border-radius: 5px;
}
QMenu::item:selected {
    background-color: #0c4a6e;
}
QProgressBar {
    background-color: #0a0f1a;
    border: 1px solid #1e293b;
    border-radius: 5px;
    text-align: center;
    height: 14px;
    color: #e2e8f0;
    font-size: 11px;
}
QProgressBar::chunk {
    background-color: #38bdf8;
    border-radius: 4px;
}
"""

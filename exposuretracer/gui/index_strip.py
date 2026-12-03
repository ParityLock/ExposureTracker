"""Custom QPainter vector search-engine indexation strip (spinning arc -> green check / red cross)."""

from __future__ import annotations

from PyQt5.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from ..indexation import SEARCH_ENGINES
from ..models import IndexCheckResult


class _VectorStatusGlyph(QWidget):
    """Crisp anti-aliased vector indicator: idle ring, spinning incomplete arc, green check, or red cross."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(16, 16)
        self._state = "idle"  # idle | checking | indexed | not_indexed | unknown
        self._angle = 0

    def set_state(self, state: str) -> None:
        self._state = state
        self.update()

    def advance_spinner(self, delta: int = 16) -> None:
        if self._state == "checking":
            self._angle = (self._angle + delta) % 360
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(2.5, 2.5, 11.0, 11.0)

        if self._state == "idle":
            pen = QPen(QColor("#475569"), 1.6)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(rect)

        elif self._state == "checking":
            # Muted gray track + smoothly rotating incomplete circle (240 deg arc)
            track_pen = QPen(QColor(71, 85, 105, 80), 1.8)
            painter.setPen(track_pen)
            painter.drawEllipse(rect)

            arc_pen = QPen(QColor("#94a3b8"), 2.0, Qt.SolidLine, Qt.RoundCap)
            painter.setPen(arc_pen)
            painter.drawArc(rect, int(-self._angle * 16), int(-235 * 16))

        elif self._state == "indexed":
            pen = QPen(QColor("#22c55e"), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            painter.setPen(pen)
            path = QPainterPath()
            path.moveTo(QPointF(3.2, 8.4))
            path.lineTo(QPointF(6.5, 11.7))
            path.lineTo(QPointF(12.8, 4.4))
            painter.drawPath(path)

        elif self._state == "not_indexed":
            pen = QPen(QColor("#f43f5e"), 2.2, Qt.SolidLine, Qt.RoundCap)
            painter.setPen(pen)
            painter.drawLine(QPointF(4.0, 4.0), QPointF(12.0, 12.0))
            painter.drawLine(QPointF(12.0, 4.0), QPointF(4.0, 12.0))

        else:  # unknown / anti-bot gate
            pen = QPen(QColor("#f59e0b"), 1.8, Qt.SolidLine, Qt.RoundCap)
            painter.setPen(pen)
            painter.drawEllipse(rect)
            painter.drawLine(QPointF(8.0, 5.2), QPointF(8.0, 8.6))
            painter.drawPoint(QPointF(8.0, 10.8))

        painter.end()


class _EngineBadge(QFrame):
    """Single search-engine pill with vector icon and engine label."""

    def __init__(self, key: str, label: str, parent=None) -> None:
        super().__init__(parent)
        self.key = key
        self.label_text = label
        self.state = "idle"

        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 3, 9, 3)
        lay.setSpacing(6)

        self.glyph = _VectorStatusGlyph(self)
        self.lbl = QLabel(label)
        lay.addWidget(self.glyph)
        lay.addWidget(self.lbl)
        self.set_state("idle", f"{label}: waiting to check repository indexation")

    def set_state(self, state: str, tooltip: str = "") -> None:
        self.state = state
        self.glyph.set_state(state)
        if tooltip:
            self.setToolTip(tooltip)

        styles = {
            "idle": ("#0a0f1a", "#1e293b", "#64748b"),
            "checking": ("#0f172a", "#334155", "#94a3b8"),
            "indexed": ("#052e16", "#166534", "#4ade80"),
            "not_indexed": ("#2c0b16", "#881337", "#fb7185"),
            "unknown": ("#2d1a04", "#92400e", "#fbbf24"),
        }
        bg, border, fg = styles.get(state, styles["idle"])
        self.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border: 1px solid {border}; border-radius: 8px; }}"
        )
        self.lbl.setStyleSheet(
            f"border: none; background: transparent; color: {fg}; font-size: 11.5px; font-weight: 600;"
        )


class IndexationStrip(QFrame):
    """Horizontal bar showing live search-engine indexation status for the target GitHub URL."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("CollectorStrip")
        self._badges: dict[str, _EngineBadge] = {}

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(8)

        title = QLabel("Repo Indexed:")
        title.setStyleSheet("color: #94a3b8; font-weight: 600; font-size: 12px;")
        title.setToolTip(
            "Checks whether major search engines have already indexed the GitHub repository URL itself."
        )
        lay.addWidget(title)

        for key, label in SEARCH_ENGINES:
            badge = _EngineBadge(key, label, self)
            self._badges[key] = badge
            lay.addWidget(badge)

        lay.addStretch(1)

        self._summary_lbl = QLabel("Not checked yet")
        self._summary_lbl.setStyleSheet("color: #64748b; font-size: 11px;")
        lay.addWidget(self._summary_lbl)

        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(30)
        self._spin_timer.timeout.connect(self._tick_spinners)
        self._spin_timer.start()

    def _tick_spinners(self) -> None:
        for badge in self._badges.values():
            badge.glyph.advance_spinner(15)

    def reset_checking(self) -> None:
        for badge in self._badges.values():
            badge.set_state("checking", f"Checking {badge.label_text} index...")
        self._summary_lbl.setText("Checking search engines...")
        self._summary_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")

    def reset_idle(self) -> None:
        for badge in self._badges.values():
            badge.set_state("idle", f"{badge.label_text}: waiting to check")
        self._summary_lbl.setText("Not checked yet")
        self._summary_lbl.setStyleSheet("color: #64748b; font-size: 11px;")

    def set_engine_checking(self, engine: str) -> None:
        badge = self._badges.get(engine)
        if badge:
            badge.set_state("checking", f"Checking {badge.label_text} index...")

    def set_engine_result(self, result: IndexCheckResult) -> None:
        badge = self._badges.get(result.engine)
        if not badge:
            return
        tip = f"{result.label}: {result.detail or result.status} ({result.duration_ms} ms)"
        badge.set_state(result.status, tip)
        self._refresh_summary()

    def apply_results(self, results: list[IndexCheckResult]) -> None:
        for res in results:
            self.set_engine_result(res)
        self._refresh_summary()

    def _refresh_summary(self) -> None:
        indexed = sum(1 for b in self._badges.values() if b.state == "indexed")
        not_idx = sum(1 for b in self._badges.values() if b.state == "not_indexed")
        checking = sum(1 for b in self._badges.values() if b.state == "checking")
        total = len(self._badges)
        if checking > 0:
            self._summary_lbl.setText(f"Indexed: {indexed}/{total} (checking {checking}...)")
            self._summary_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")
        else:
            self._summary_lbl.setText(f"Indexed: {indexed}/{total} | Missing: {not_idx}")
            color = "#4ade80" if indexed > 0 else "#fb7185"
            self._summary_lbl.setStyleSheet(f"color: {color}; font-size: 11px; font-weight: 600;")

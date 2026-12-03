"""Live 60fps animated PyQt5 QGraphicsView real-time exposure spread graph."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from PyQt5.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import (
    QBrush,
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
    QWheelEvent,
)
from PyQt5.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
)

from ..models import Mention, RepoTarget, RepostEdge, ScanReport
from .theme import EDGE_COLORS, PLATFORM_COLORS


@dataclass
class _SimNode:
    node_id: str
    item: "_GraphNodeItem"
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0
    radius: float = 14.0
    fixed: bool = False
    is_hub: bool = False
    mention: Mention | None = None
    spawn_progress: float = 0.15


@dataclass
class _SimEdge:
    source_id: str
    target_id: str
    relation: str
    item: QGraphicsPathItem
    arrow_item: QGraphicsPathItem


class _GraphNodeItem(QGraphicsEllipseItem):
    """Interactive draggable graph node with glow ring and label."""

    def __init__(
        self,
        node_id: str,
        label: str,
        color_hex: str,
        radius: float,
        is_hub: bool,
        on_click,
        on_drag,
    ) -> None:
        super().__init__(-radius, -radius, radius * 2, radius * 2)
        self.node_id = node_id
        self.radius = radius
        self.is_hub = is_hub
        self.is_patient_zero = False
        self.is_selected_custom = False
        self._base_color = QColor(color_hex)
        self._on_click = on_click
        self._on_drag = on_drag
        self._dragging = False

        self.setFlag(QGraphicsItem.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.ItemSendsGeometryChanges, True)
        self.setAcceptHoverEvents(True)
        self.setZValue(20 if is_hub else 10)
        self.setCursor(Qt.PointingHandCursor)

        self._label = QGraphicsSimpleTextItem(label, self)
        font = QFont("Segoe UI", 8 if not is_hub else 9)
        font.setBold(is_hub)
        self._label.setFont(font)
        self._label.setBrush(QBrush(QColor("#e2e8f0")))
        self._position_label()
        self._refresh_style()

    def _position_label(self) -> None:
        rect = self._label.boundingRect()
        self._label.setPos(-rect.width() / 2.0, self.radius + 5.0)

    def update_visual(
        self,
        label: str,
        radius: float,
        is_patient_zero: bool = False,
        tooltip: str = "",
    ) -> None:
        self.radius = radius
        self.is_patient_zero = is_patient_zero
        self.setRect(-radius, -radius, radius * 2, radius * 2)
        self._label.setText(label)
        self._position_label()
        if tooltip:
            self.setToolTip(tooltip)
        self._refresh_style()

    def set_selected_visual(self, selected: bool) -> None:
        self.is_selected_custom = selected
        self._refresh_style()

    def _refresh_style(self) -> None:
        self.setBrush(QBrush(self._base_color))
        if self.is_selected_custom:
            self.setPen(QPen(QColor("#ffffff"), 3.0))
        elif self.is_patient_zero:
            self.setPen(QPen(QColor("#fbbf24"), 3.0))
        elif self.is_hub:
            self.setPen(QPen(QColor("#38bdf8"), 2.5))
        else:
            self.setPen(QPen(QColor("#070b12"), 1.8))

    def paint(self, painter: QPainter, option, widget=None) -> None:
        if self.is_patient_zero:
            halo_pen = QPen(QColor(245, 158, 11, 175), 2.4)
            painter.setPen(halo_pen)
            painter.setBrush(Qt.NoBrush)
            r = self.radius + 7.5
            painter.drawEllipse(QRectF(-r, -r, r * 2, r * 2))
        elif self.is_hub:
            grad = QRadialGradient(0, 0, self.radius + 14)
            grad.setColorAt(0.4, QColor(56, 189, 248, 85))
            grad.setColorAt(1.0, QColor(56, 189, 248, 0))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(grad))
            r = self.radius + 14
            painter.drawEllipse(QRectF(-r, -r, r * 2, r * 2))
        super().paint(painter, option, widget)

    def mousePressEvent(self, event) -> None:
        self._dragging = True
        self._on_click(self.node_id)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._dragging = False
        super().mouseReleaseEvent(event)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged and self._dragging:
            pos: QPointF = value
            self._on_drag(self.node_id, pos.x(), pos.y())
        return super().itemChange(change, value)


class LiveExposureGraphView(QGraphicsView):
    """Real-time animated force-directed spread graph with radar sweep while scanning."""

    mention_selected = pyqtSignal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self._scene.setSceneRect(-1800, -1400, 3600, 2800)
        self.setScene(self._scene)
        self.setRenderHint(QPainter.Antialiasing, True)
        self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(QBrush(QColor("#070b12")))
        self.setFrameShape(QGraphicsView.NoFrame)

        self._nodes: dict[str, _SimNode] = {}
        self._edges: list[_SimEdge] = []
        self._selected_id: str | None = None
        self._show_cascades: bool = True
        self._scanning: bool = False
        self._radar_angle: float = 0.0
        self._physics_energy: int = 0
        self._hub_id = "__target_repo__"

        self._timer = QTimer(self)
        self._timer.setInterval(20)  # ~50fps smooth animation
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_scanning(self, active: bool) -> None:
        self._scanning = active
        if active:
            self._physics_energy = max(self._physics_energy, 180)
        self.viewport().update()

    def set_show_cascades(self, visible: bool) -> None:
        self._show_cascades = visible
        for edge in self._edges:
            if edge.relation == "probable_cascade":
                edge.item.setVisible(visible)
                edge.arrow_item.setVisible(visible)

    def clear_graph(self) -> None:
        self._scene.clear()
        self._nodes.clear()
        self._edges.clear()
        self._selected_id = None
        self._physics_energy = 0

    def set_target_hub(self, target: RepoTarget) -> None:
        """Place or update the central repository anchor node."""
        label = target.full_name
        tip = f"Target Repository: {target.full_name}\nStars: {target.stars} | Forks: {target.forks}"
        if self._hub_id in self._nodes:
            node = self._nodes[self._hub_id]
            node.item.update_visual(label, 22.0, tooltip=tip)
            return

        item = _GraphNodeItem(
            node_id=self._hub_id,
            label=label,
            color_hex="#0ea5e9",
            radius=22.0,
            is_hub=True,
            on_click=self._handle_node_click,
            on_drag=self._handle_node_drag,
        )
        item.setToolTip(tip)
        item.setPos(0.0, 0.0)
        self._scene.addItem(item)
        self._nodes[self._hub_id] = _SimNode(
            node_id=self._hub_id,
            item=item,
            x=0.0,
            y=0.0,
            radius=22.0,
            fixed=True,
            is_hub=True,
            spawn_progress=1.0,
        )
        self.centerOn(0.0, 0.0)

    def add_live_mentions(self, mentions: list[Mention]) -> int:
        """Stream newly discovered mentions onto the live graph with spring entry."""
        added = 0
        for m in mentions:
            nid = m.canonical_url
            if not nid or nid in self._nodes:
                continue
            angle = random.uniform(0.0, math.tau)
            dist = random.uniform(135.0, 240.0)
            x = math.cos(angle) * dist
            y = math.sin(angle) * dist
            radius = self._radius_for_score(m.exposure_score)
            color = PLATFORM_COLORS.get(m.platform, "#64748b")
            label = m.platform
            tip = (
                f"[{m.platform.upper()}] {m.title}\n"
                f"Author: {m.author or 'unknown'} | Score: {m.exposure_score:.1f}\n"
                f"Date: {m.published_at or 'undated'}\n{m.canonical_url}"
            )
            item = _GraphNodeItem(
                node_id=nid,
                label=label,
                color_hex=color,
                radius=radius,
                is_hub=False,
                on_click=self._handle_node_click,
                on_drag=self._handle_node_drag,
            )
            item.setToolTip(tip)
            item.setPos(x, y)
            item.setScale(0.15)
            self._scene.addItem(item)

            self._nodes[nid] = _SimNode(
                node_id=nid,
                item=item,
                x=x,
                y=y,
                radius=radius,
                mention=m,
                spawn_progress=0.15,
            )

            # Temporary soft discovery ray from repo hub until final repost chains replace it
            if self._hub_id in self._nodes:
                self._add_edge(self._hub_id, nid, "discovery")
            added += 1

        if added > 0:
            self._physics_energy = max(self._physics_energy, 220)
        return added

    def apply_final_report(self, report: ScanReport) -> None:
        """Synchronize graph with final verified mentions, Patient Zero, and repost chains."""
        self.set_target_hub(report.target)

        valid_ids = {self._hub_id} | {m.canonical_url for m in report.mentions}

        # Remove any preview nodes rejected by final noise filter
        for stale_id in list(self._nodes.keys()):
            if stale_id not in valid_ids:
                self._scene.removeItem(self._nodes[stale_id].item)
                del self._nodes[stale_id]

        # Clear temporary discovery edges and rebuild with real repost chains
        for edge in self._edges:
            self._scene.removeItem(edge.item)
            self._scene.removeItem(edge.arrow_item)
        self._edges.clear()

        # Add any mentions not yet on canvas & update existing nodes
        self.add_live_mentions(report.mentions)
        for m in report.mentions:
            node = self._nodes.get(m.canonical_url)
            if not node:
                continue
            node.mention = m
            node.radius = self._radius_for_score(m.exposure_score)
            prefix = "[P0] " if m.is_patient_zero else ""
            label = f"{prefix}{m.platform}"
            tip = (
                f"{'PATIENT ZERO - ' if m.is_patient_zero else ''}[{m.platform.upper()}] {m.title}\n"
                f"Author: {m.author or 'unknown'} | Score: {m.exposure_score:.1f} | "
                f"Eng: {m.likes}/{m.comments}/{m.reposts}\n"
                f"Date: {m.published_at or 'undated'}\n{m.canonical_url}"
            )
            node.item.update_visual(label, node.radius, is_patient_zero=m.is_patient_zero, tooltip=tip)
            if m.is_patient_zero:
                node.item.setZValue(18)

        # Link Patient Zero to Target Hub
        if report.patient_zero and report.patient_zero.canonical_url in self._nodes:
            self._add_edge(self._hub_id, report.patient_zero.canonical_url, "discovery")

        # Draw real propagation edges
        connected_targets: set[str] = set()
        for e in report.edges:
            if e.source_id in self._nodes and e.target_id in self._nodes:
                self._add_edge(e.source_id, e.target_id, e.relation)
                connected_targets.add(e.target_id)

        # Connect isolated mentions lightly to hub so graph stays cohesive
        for m in report.mentions:
            if (
                m.canonical_url not in connected_targets
                and (not report.patient_zero or m.canonical_url != report.patient_zero.canonical_url)
            ):
                self._add_edge(self._hub_id, m.canonical_url, "discovery")

        self._physics_energy = 260
        self._redraw_edges()

    def focus_mention(self, canonical_url: str) -> None:
        node = self._nodes.get(canonical_url)
        if not node:
            return
        self._handle_node_click(canonical_url)
        self.centerOn(node.item)

    def reset_view(self) -> None:
        self.resetTransform()
        self.centerOn(0.0, 0.0)

    def resettle(self) -> None:
        self._physics_energy = 240

    def _radius_for_score(self, score: float) -> float:
        return max(9.0, min(25.0, 8.0 + math.sqrt(max(1.0, score)) * 1.45))

    def _add_edge(self, src: str, dst: str, relation: str) -> None:
        path_item = QGraphicsPathItem()
        color = QColor(EDGE_COLORS.get(relation, "#475569"))
        width = 2.2 if relation == "direct_citation" else (1.5 if relation != "discovery" else 1.0)
        style = Qt.DashLine if relation in ("probable_cascade", "discovery") else Qt.SolidLine
        if relation == "discovery":
            color.setAlpha(110)
        pen = QPen(color, width, style)
        path_item.setPen(pen)
        path_item.setZValue(2)
        self._scene.addItem(path_item)

        arrow_item = QGraphicsPathItem()
        arrow_item.setBrush(QBrush(color))
        arrow_item.setPen(QPen(Qt.NoPen))
        arrow_item.setZValue(3)
        self._scene.addItem(arrow_item)

        if relation == "probable_cascade" and not self._show_cascades:
            path_item.setVisible(False)
            arrow_item.setVisible(False)

        self._edges.append(_SimEdge(src, dst, relation, path_item, arrow_item))

    def _handle_node_click(self, node_id: str) -> None:
        if self._selected_id and self._selected_id in self._nodes:
            self._nodes[self._selected_id].item.set_selected_visual(False)
        self._selected_id = node_id
        node = self._nodes.get(node_id)
        if node:
            node.item.set_selected_visual(True)
            if node.mention is not None:
                self.mention_selected.emit(node.mention)

    def _handle_node_drag(self, node_id: str, x: float, y: float) -> None:
        node = self._nodes.get(node_id)
        if node:
            node.x = x
            node.y = y
            node.vx = 0.0
            node.vy = 0.0
            self._redraw_edges()

    def _tick(self) -> None:
        if self._scanning:
            self._radar_angle = (self._radar_angle + 2.8) % 360.0
            self.viewport().update()

        # Smooth entry pop-in animation for freshly spawned nodes
        animating_scale = False
        for n in self._nodes.values():
            if n.spawn_progress < 1.0:
                n.spawn_progress = min(1.0, n.spawn_progress + 0.09)
                n.item.setScale(n.spawn_progress)
                animating_scale = True

        if self._physics_energy > 0:
            self._step_physics()
            self._physics_energy -= 1
            self._redraw_edges()
        elif animating_scale:
            self._redraw_edges()

    def _step_physics(self) -> None:
        nodes = list(self._nodes.values())
        count = len(nodes)
        if count < 2:
            return

        repulse = 4200.0
        for i in range(count):
            a = nodes[i]
            for j in range(i + 1, count):
                b = nodes[j]
                dx = b.x - a.x
                dy = b.y - a.y
                d2 = dx * dx + dy * dy + 40.0
                d = math.sqrt(d2)
                force = repulse / d2
                fx = (dx / d) * force
                fy = (dy / d) * force
                if not a.fixed:
                    a.vx -= fx
                    a.vy -= fy
                if not b.fixed:
                    b.vx += fx
                    b.vy += fy

        for edge in self._edges:
            a = self._nodes.get(edge.source_id)
            b = self._nodes.get(edge.target_id)
            if not a or not b:
                continue
            dx = b.x - a.x
            dy = b.y - a.y
            d = math.sqrt(dx * dx + dy * dy) or 1.0
            target_len = 110.0 if edge.relation == "direct_citation" else (185.0 if edge.relation == "discovery" else 145.0)
            k = 0.018 if edge.relation != "discovery" else 0.010
            f = (d - target_len) * k
            fx = (dx / d) * f
            fy = (dy / d) * f
            if not a.fixed:
                a.vx += fx
                a.vy += fy
            if not b.fixed:
                b.vx -= fx
                b.vy -= fy

        for n in nodes:
            if n.fixed or n.item._dragging:
                continue
            # Gentle gravity toward origin
            n.vx -= n.x * 0.0025
            n.vy -= n.y * 0.0025
            n.vx *= 0.84
            n.vy *= 0.84
            n.x += max(-24.0, min(24.0, n.vx))
            n.y += max(-24.0, min(24.0, n.vy))
            n.item.setPos(n.x, n.y)

    def _redraw_edges(self) -> None:
        for edge in self._edges:
            a = self._nodes.get(edge.source_id)
            b = self._nodes.get(edge.target_id)
            if not a or not b:
                continue
            path = QPainterPath(QPointF(a.x, a.y))
            path.lineTo(QPointF(b.x, b.y))
            edge.item.setPath(path)

            if edge.relation == "discovery":
                edge.arrow_item.setPath(QPainterPath())
                continue

            ang = math.atan2(b.y - a.y, b.x - a.x)
            tip_x = b.x - math.cos(ang) * (b.radius + 4.0)
            tip_y = b.y - math.sin(ang) * (b.radius + 4.0)
            p1 = QPointF(tip_x, tip_y)
            p2 = QPointF(tip_x - 8.0 * math.cos(ang - 0.45), tip_y - 8.0 * math.sin(ang - 0.45))
            p3 = QPointF(tip_x - 8.0 * math.cos(ang + 0.45), tip_y - 8.0 * math.sin(ang + 0.45))
            arrow = QPainterPath()
            arrow.addPolygon(QPolygonF([p1, p2, p3]))
            arrow.closeSubpath()
            edge.arrow_item.setPath(arrow)

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawBackground(painter, rect)
        # Subtle concentric radar rings centered at (0, 0)
        painter.save()
        for r, alpha in ((140, 26), (260, 20), (390, 14), (530, 10)):
            painter.setPen(QPen(QColor(56, 189, 248, alpha), 1.0))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(QRectF(-r, -r, r * 2, r * 2))

        if self._scanning:
            sweep_rect = QRectF(-390, -390, 780, 780)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor(56, 189, 248, 22)))
            painter.drawPie(sweep_rect, int(-self._radar_angle * 16), int(-48 * 16))
        painter.restore()

    def wheelEvent(self, event: QWheelEvent) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        self.scale(factor, factor)

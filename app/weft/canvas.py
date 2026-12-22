"""Node-graph canvas: nodes, typed ports, bezier connections, live run status."""
from __future__ import annotations

import json
import math

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath,
                           QPainterPathStroker, QPen, QTransform)
from PySide6.QtWidgets import (QGraphicsDropShadowEffect, QGraphicsItem, QGraphicsObject, QGraphicsPathItem,
                               QGraphicsScene, QGraphicsView)

from .graph import KIND_LABELS, input_ports, node_subtitle, node_title, output_ports
from .theme import KIND_COLORS, SEVERITY_COLORS, STATUS_COLORS, Theme, shape_color

MIME = "application/x-weft-item"
NODE_W = 236
HEADER_H = 40
ROW_H = 22
PORT_R = 6.0
GRID = 20


def node_height(n_in, n_out):
    return HEADER_H + max(n_in, n_out, 1) * ROW_H + 12


class PortItem(QGraphicsItem):
    def __init__(self, node_item, info, is_input: bool):
        super().__init__(node_item)
        self.node_item = node_item
        self.info = info
        self.key = info.key
        self.is_input = is_input
        self.color = shape_color(info.shape)
        self.connected = False
        self.hover = False
        self.setAcceptHoverEvents(True)
        tip = f"<b>{info.label}</b> &nbsp;<i>{info.shape}</i>"
        if info.detail:
            tip += f"<br><code>{_esc(info.detail)}</code>"
        if is_input and info.required:
            tip += "<br><span>required</span>"
        self.setToolTip(tip)
        self.setZValue(2)

    def boundingRect(self):
        r = PORT_R + 4
        return QRectF(-r, -r, 2 * r, 2 * r)

    def paint(self, p, opt, w=None):
        p.setRenderHint(QPainter.Antialiasing)
        r = PORT_R + (1.5 if self.hover else 0)
        shape = self.info.shape
        pen = QPen(self.color, 2)
        if self.is_input and self.info.required and not self.connected:
            pen = QPen(QColor(SEVERITY_COLORS["error"]), 2)
        p.setPen(pen)
        p.setBrush(self.color if self.connected or self.hover else QColor(Theme.node_bg))
        if shape.startswith("tuple"):
            p.drawRoundedRect(QRectF(-r, -r, 2 * r, 2 * r), 2.5, 2.5)
        elif shape in ("val", "each"):
            path = QPainterPath()
            path.moveTo(0, -r)
            path.lineTo(r, 0)
            path.lineTo(0, r)
            path.lineTo(-r, 0)
            path.closeSubpath()
            p.drawPath(path)
        else:
            p.drawEllipse(QPointF(0, 0), r, r)

    def hoverEnterEvent(self, e):
        self.hover = True
        self.update()

    def hoverLeaveEvent(self, e):
        self.hover = False
        self.update()

    def scene_pos(self):
        return self.mapToScene(QPointF(0, 0))


def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class NodeItem(QGraphicsObject):
    def __init__(self, canvas, project, wf, node):
        super().__init__()
        self.canvas = canvas
        self.node = node
        self.node_id = node.id
        self.kind = node.kind
        self.title = node_title(project, node)
        self.subtitle = node_subtitle(project, node)
        self.color = QColor(KIND_COLORS.get(node.kind, "#666"))
        ins = input_ports(project, wf, node)
        outs = output_ports(project, wf, node)
        self.h = node_height(len(ins), len(outs))
        self.in_ports, self.out_ports = {}, {}
        for i, info in enumerate(ins):
            pi = PortItem(self, info, True)
            pi.setPos(0, HEADER_H + 6 + ROW_H * i + ROW_H / 2)
            self.in_ports[info.key] = pi
        for i, info in enumerate(outs):
            po = PortItem(self, info, False)
            po.setPos(NODE_W, HEADER_H + 6 + ROW_H * i + ROW_H / 2)
            self.out_ports[info.key] = po
        self.edges = []
        self.status = None  # dict of counts
        self.problems = []  # [(severity, msg)]
        self.pulse = 0.0
        self.readonly_badge = False
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable |
                      QGraphicsItem.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.setPos(node.x, node.y)
        self.setZValue(1)
        self.setCacheMode(QGraphicsItem.DeviceCoordinateCache)
        sh = QGraphicsDropShadowEffect()
        sh.setBlurRadius(18)
        sh.setOffset(0, 3)
        sh.setColor(QColor(0, 0, 0, 110 if Theme.dark else 45))
        self.setGraphicsEffect(sh)
        comment = (node.props.get("comment") or "").strip()
        tip = f"<b>{_esc(self.title)}</b><br>{KIND_LABELS.get(node.kind, node.kind)} · {_esc(self.subtitle)}"
        if comment:
            tip += f"<br><i>{_esc(comment)}</i>"
        self.base_tip = tip
        self.setToolTip(tip)

    def boundingRect(self):
        return QRectF(-PORT_R - 4, -6, NODE_W + 2 * PORT_R + 8, self.h + 12)

    def shape(self):
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, NODE_W, self.h), 8, 8)
        return path

    def status_state(self):
        s = self.status
        if not s:
            return None
        if s.get("failed"):
            return "failed"
        if s.get("running") or s.get("submitted"):
            return "running"
        if s.get("completed") or s.get("cached"):
            return "completed" if s.get("completed") else "cached"
        return None

    def paint(self, p, opt, w=None):
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        rect = QRectF(0, 0, NODE_W, self.h)
        selected = self.isSelected()
        st = self.status_state()
        # body
        p.setPen(Qt.NoPen)
        p.setBrush(Theme.node_bg)
        p.drawRoundedRect(rect, 8, 8)
        # header
        hdr = QPainterPath()
        hdr.addRoundedRect(QRectF(0, 0, NODE_W, HEADER_H), 8, 8)
        hdr.addRect(QRectF(0, HEADER_H - 8, NODE_W, 8))
        g = QLinearGradient(0, 0, NODE_W, 0)
        c1 = QColor(self.color)
        c2 = QColor(self.color).darker(125)
        c1.setAlpha(235)
        c2.setAlpha(235)
        g.setColorAt(0, c1)
        g.setColorAt(1, c2)
        p.setBrush(g)
        p.drawPath(hdr.simplified())
        # border
        if st:
            col = QColor(STATUS_COLORS[st])
            width = 2.5
            if st == "running":
                col.setAlphaF(0.55 + 0.45 * abs(math.sin(self.pulse)))
                width = 3
        else:
            col = Theme.accent if selected else Theme.node_border
            width = 2 if selected else 1
        p.setPen(QPen(col, width))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(rect, 8, 8)
        if selected and st:
            p.setPen(QPen(Theme.accent, 1.2, Qt.DashLine))
            p.drawRoundedRect(rect.adjusted(-4, -4, 4, 4), 10, 10)
        # title
        f = QFont(Theme.ui)
        f.setBold(True)
        f.setPointSizeF(max(8.0, Theme.ui.pointSizeF() * 1.0))
        p.setFont(f)
        p.setPen(QColor("#ffffff"))
        fm = QFontMetrics(f)
        right_pad = 70 if self.status else 12
        p.drawText(QRectF(10, 3, NODE_W - 10 - right_pad, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(self.title, Qt.ElideRight, int(NODE_W - 10 - right_pad)))
        f2 = QFont(Theme.ui)
        f2.setPointSizeF(max(7.0, Theme.ui.pointSizeF() * 0.82))
        p.setFont(f2)
        p.setPen(QColor(255, 255, 255, 190))
        fm2 = QFontMetrics(f2)
        p.drawText(QRectF(10, 21, NODE_W - 20, 16), Qt.AlignLeft | Qt.AlignVCenter,
                   fm2.elidedText(self.subtitle, Qt.ElideRight, NODE_W - 20))
        # status pill
        if self.status:
            s = self.status
            done = s.get("completed", 0) + s.get("cached", 0)
            total = done + s.get("running", 0) + s.get("submitted", 0) + s.get("failed", 0)
            mark = {"failed": "✗", "running": "▶", "completed": "✓", "cached": "↻"}.get(st, "")
            txt = f"{mark} {done}/{total}"
            pill = QRectF(NODE_W - 66, 8, 58, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 90))
            p.drawRoundedRect(pill, 10, 10)
            p.setPen(QColor(STATUS_COLORS.get(st, "#ffffff")).lighter(130))
            p.drawText(pill, Qt.AlignCenter, txt)
        # ports labels
        p.setFont(f2)
        p.setPen(Theme.text)
        for key, pi in self.in_ports.items():
            y = pi.pos().y()
            lab = fm2.elidedText(pi.info.label, Qt.ElideRight, NODE_W // 2 - 14)
            p.drawText(QRectF(12, y - 9, NODE_W / 2 - 12, 18), Qt.AlignLeft | Qt.AlignVCenter, lab)
        for key, po in self.out_ports.items():
            y = po.pos().y()
            lab = fm2.elidedText(po.info.label, Qt.ElideRight, NODE_W // 2 - 14)
            p.drawText(QRectF(NODE_W / 2, y - 9, NODE_W / 2 - 12, 18), Qt.AlignRight | Qt.AlignVCenter, lab)
        # problems badge
        if self.problems:
            sev = "error" if any(s == "error" for s, _m in self.problems) else (
                "warning" if any(s == "warning" for s, _m in self.problems) else "info")
            p.setPen(QPen(QColor("#ffffff"), 1.5))
            p.setBrush(QColor(SEVERITY_COLORS[sev]))
            p.drawEllipse(QPointF(NODE_W - 2, -2), 8, 8)
            ff = QFont(Theme.ui)
            ff.setBold(True)
            ff.setPointSizeF(7.5)
            p.setFont(ff)
            p.drawText(QRectF(NODE_W - 10, -10, 16, 16), Qt.AlignCenter, "!" if sev != "info" else "i")

    def set_problems(self, probs):
        self.problems = probs
        tip = self.base_tip
        if probs:
            tip += "<hr>" + "<br>".join(f"<span style='color:{SEVERITY_COLORS[s]}'>●</span> {_esc(m)}"
                                         for s, m in probs)
        self.setToolTip(tip)
        self.update()

    def set_status(self, status):
        self.status = status
        self.update()

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionChange and self.canvas.snap:
            v = value
            return QPointF(round(v.x() / GRID) * GRID, round(v.y() / GRID) * GRID)
        if change == QGraphicsItem.ItemPositionHasChanged:
            for e in self.edges:
                e.update_path()
        if change == QGraphicsItem.ItemSelectedHasChanged:
            for e in self.edges:
                e.update()
        return super().itemChange(change, value)

    def mouseDoubleClickEvent(self, e):
        self.canvas.nodeActivated.emit(self.node_id)
        super().mouseDoubleClickEvent(e)

    def contextMenuEvent(self, e):
        if not self.isSelected():
            self.scene().clearSelection()
            self.setSelected(True)
        self.canvas.contextRequested.emit(self.node_id, "", e.screenPos(), e.scenePos())


class EdgeItem(QGraphicsPathItem):
    def __init__(self, canvas, edge, src: PortItem, dst: PortItem):
        super().__init__()
        self.canvas = canvas
        self.edge = edge
        self.edge_id = edge.id
        self.src = src
        self.dst = dst
        self.flow = False
        self.dash_offset = 0.0
        self.warn = False
        self.hover = False
        self.setFlags(QGraphicsItem.ItemIsSelectable)
        self.setAcceptHoverEvents(True)
        self.setZValue(0)
        src.connected = True
        dst.connected = True
        src.node_item.edges.append(self)
        dst.node_item.edges.append(self)
        self.setToolTip(f"{src.node_item.title}.{src.key} → {dst.node_item.title}.{dst.key}"
                        f"<br><i>{src.info.shape}</i>")
        self.update_path()

    def update_path(self):
        a = self.src.scene_pos()
        b = self.dst.scene_pos()
        self.setPath(bezier(a, b))

    def shape(self):
        s = QPainterPathStroker()
        s.setWidth(12)
        return s.createStroke(self.path())

    def boundingRect(self):
        return self.path().boundingRect().adjusted(-8, -8, 8, 8)

    def hoverEnterEvent(self, e):
        self.hover = True
        self.update()

    def hoverLeaveEvent(self, e):
        self.hover = False
        self.update()

    def paint(self, p, opt, w=None):
        p.setRenderHint(QPainter.Antialiasing)
        col = QColor(self.src.color)
        highlighted = self.isSelected() or self.src.node_item.isSelected() or self.dst.node_item.isSelected()
        width = 2.2
        if self.isSelected():
            col = Theme.accent
            width = 3.2
        elif self.hover or highlighted:
            col = col.lighter(125)
            width = 2.8
        elif self.canvas.dim_unselected and self.scene() and self.scene().selectedItems():
            col.setAlpha(110)
        pen = QPen(col, width)
        pen.setCapStyle(Qt.RoundCap)
        if self.warn:
            pen.setStyle(Qt.DashLine)
            pen.setColor(QColor(SEVERITY_COLORS["warning"]))
        if self.flow:
            pen.setStyle(Qt.CustomDashLine)
            pen.setDashPattern([4, 3])
            pen.setDashOffset(-self.dash_offset)
            pen.setColor(QColor(STATUS_COLORS["running"]))
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(self.path())

    def contextMenuEvent(self, e):
        self.scene().clearSelection()
        self.setSelected(True)
        self.canvas.contextRequested.emit("", self.edge_id, e.screenPos(), e.scenePos())


def bezier(a: QPointF, b: QPointF) -> QPainterPath:
    path = QPainterPath(a)
    dx = max(60.0, abs(b.x() - a.x()) * 0.5)
    if b.x() < a.x():
        dx = max(dx, 120.0)
    path.cubicTo(QPointF(a.x() + dx, a.y()), QPointF(b.x() - dx, b.y()), b)
    return path


class Scene(QGraphicsScene):
    def drawBackground(self, p, rect):
        p.fillRect(rect, Theme.canvas_bg)
        view = self.views()[0] if self.views() else None
        scale = view.transform().m11() if view else 1
        if scale < 0.35:
            return
        left = int(math.floor(rect.left() / GRID) * GRID)
        top = int(math.floor(rect.top() / GRID) * GRID)
        minor, major = [], []
        x = left
        while x < rect.right():
            (major if x % (GRID * 5) == 0 else minor).append(QLineF(x, rect.top(), x, rect.bottom()))
            x += GRID
        y = top
        while y < rect.bottom():
            (major if y % (GRID * 5) == 0 else minor).append(QLineF(rect.left(), y, rect.right(), y))
            y += GRID
        p.setPen(QPen(Theme.canvas_grid, 0))
        p.drawLines(minor)
        p.setPen(QPen(Theme.canvas_grid_major, 0))
        p.drawLines(major)


class Canvas(QGraphicsView):
    selectionChangedNodes = Signal(list)
    reconnectRequested = Signal(str, str, str, str, str)  # old edge id ("" for none), src, sport, dst, dport
    disconnectRequested = Signal(list)  # edge ids
    deleteRequested = Signal(list, list)  # node ids, edge ids
    nodesMoved = Signal(dict)  # id -> (x, y)
    nodeActivated = Signal(str)
    dropRequested = Signal(dict, QPointF)
    contextRequested = Signal(str, str, object, QPointF)  # node_id, edge_id, screen pos, scene pos
    quickAddRequested = Signal(str, str, bool, object, QPointF)  # node_id, port, from_output, screenpos, scenepos

    def __init__(self, parent=None):
        super().__init__(parent)
        self.scene_ = Scene(self)
        self.scene_.setSceneRect(-20000, -20000, 40000, 40000)
        self.setScene(self.scene_)
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setAcceptDrops(True)
        self.setFrameShape(QGraphicsView.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.nodes = {}
        self.edges = {}
        self.snap = True
        self.dim_unselected = True
        self._drag_port = None
        self._temp = None
        self._panning = None
        self._press_pos = {}
        self._suppress_sel = False
        self.scene_.selectionChanged.connect(self._on_selection)
        self._anim = QTimer(self)
        self._anim.setInterval(60)
        self._anim.timeout.connect(self._tick)
        self.wf_id = None
        self.setFocusPolicy(Qt.StrongFocus)

    # building --------------------------------------------------------------
    def rebuild(self, project, wf):
        sel = set(self.selected_node_ids())
        sel_edges = {e.edge_id for e in self.edges.values() if e.isSelected()}
        statuses = {nid: it.status for nid, it in self.nodes.items() if it.status}
        self._suppress_sel = True
        self.scene_.clear()
        self.nodes.clear()
        self.edges.clear()
        self._temp = None
        self.wf_id = wf.id
        for n in wf.nodes.values():
            item = NodeItem(self, project, wf, n)
            self.scene_.addItem(item)
            self.nodes[n.id] = item
            if n.id in sel:
                item.setSelected(True)
            if n.id in statuses:
                item.status = statuses[n.id]
        for e in wf.edges:
            s = self.nodes.get(e.src)
            d = self.nodes.get(e.dst)
            if not s or not d:
                continue
            sp = s.out_ports.get(e.src_port)
            dp = d.in_ports.get(e.dst_port)
            if not sp or not dp:
                continue
            item = EdgeItem(self, e, sp, dp)
            self.scene_.addItem(item)
            self.edges[e.id] = item
            if e.id in sel_edges:
                item.setSelected(True)
        self._suppress_sel = False
        self._update_anim()

    def selected_node_ids(self):
        return [it.node_id for it in self.scene_.selectedItems() if isinstance(it, NodeItem)]

    def selected_edge_ids(self):
        return [it.edge_id for it in self.scene_.selectedItems() if isinstance(it, EdgeItem)]

    def select_nodes(self, ids, center=False):
        self.scene_.clearSelection()
        for nid in ids:
            it = self.nodes.get(nid)
            if it:
                it.setSelected(True)
                if center:
                    self.centerOn(it.sceneBoundingRect().center())

    def _on_selection(self):
        if self._suppress_sel:
            return
        self.selectionChangedNodes.emit(self.selected_node_ids())
        for e in self.edges.values():
            e.update()

    # status / problems --------------------------------------------------------
    def set_problems(self, by_node: dict):
        for nid, it in self.nodes.items():
            it.set_problems(by_node.get(nid, []))

    def set_status(self, by_node: dict):
        for nid, it in self.nodes.items():
            it.set_status(by_node.get(nid))
        for e in self.edges.values():
            st = e.src.node_item.status_state()
            dst_st = e.dst.node_item.status_state()
            e.flow = st in ("running", "completed") and dst_st == "running"
        self._update_anim()

    def set_edge_warnings(self, edge_ids: set):
        for eid, e in self.edges.items():
            e.warn = eid in edge_ids
            e.update()

    def _update_anim(self):
        running = any(it.status_state() == "running" for it in self.nodes.values())
        if running and not self._anim.isActive():
            self._anim.start()
        elif not running and self._anim.isActive():
            self._anim.stop()

    def _tick(self):
        for it in self.nodes.values():
            if it.status_state() == "running":
                it.pulse += 0.18
                it.update()
        for e in self.edges.values():
            if e.flow:
                e.dash_offset = (e.dash_offset + 1.2) % 70
                e.update()

    # view ---------------------------------------------------------------------
    def fit(self):
        if not self.nodes:
            self.resetTransform()
            self.centerOn(0, 0)
            return
        r = QRectF()
        for it in self.nodes.values():
            r = r.united(it.sceneBoundingRect())
        r = r.adjusted(-60, -60, 60, 60)
        self.fitInView(r, Qt.KeepAspectRatio)
        if self.transform().m11() > 1.2:
            self.setTransform(QTransform.fromScale(1.2, 1.2))
            self.centerOn(r.center())

    def zoom(self, factor):
        s = self.transform().m11() * factor
        if 0.12 <= s <= 3.0:
            self.scale(factor, factor)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ShiftModifier:
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - e.angleDelta().y())
            return
        if e.modifiers() & Qt.ControlModifier or True:
            d = e.angleDelta().y()
            if d:
                self.zoom(1.15 if d > 0 else 1 / 1.15)

    def visible_center(self) -> QPointF:
        return self.mapToScene(self.viewport().rect().center())

    # interaction ----------------------------------------------------------------
    def _port_at(self, scene_pos, radius=12):
        rect = QRectF(scene_pos.x() - radius, scene_pos.y() - radius, 2 * radius, 2 * radius)
        best, bd = None, 1e9
        for it in self.scene_.items(rect):
            if isinstance(it, PortItem):
                d = QLineF(it.scene_pos(), scene_pos).length()
                if d < bd:
                    best, bd = it, d
        return best

    def mousePressEvent(self, e):
        sp = self.mapToScene(e.position().toPoint())
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and e.modifiers() & Qt.AltModifier):
            self._panning = e.position()
            self.setCursor(Qt.ClosedHandCursor)
            return
        if e.button() == Qt.LeftButton:
            port = self._port_at(sp)
            if port is not None:
                self._detach = None
                if port.is_input and port.connected and not (e.modifiers() & Qt.ShiftModifier):
                    # pick up the existing connection and drag it from its source
                    for eid, ei in list(self.edges.items()):
                        if ei.dst is port:
                            self._drag_port = ei.src
                            self._detach = eid
                            ei.setVisible(False)
                            break
                    else:
                        self._drag_port = port
                else:
                    self._drag_port = port
                self._temp = QGraphicsPathItem()
                pen = QPen(self._drag_port.color if self._drag_port else Theme.accent, 2.4, Qt.DashLine)
                self._temp.setPen(pen)
                self._temp.setZValue(5)
                self.scene_.addItem(self._temp)
                self._update_temp(sp)
                return
            self._press_pos = {nid: it.pos() for nid, it in self.nodes.items()}
        super().mousePressEvent(e)

    def _update_temp(self, sp):
        if not self._temp or not self._drag_port or self._drag_port.scene() is None:
            return
        a = self._drag_port.scene_pos()
        target = self._port_at(sp)
        b = target.scene_pos() if target is not None and target.is_input != self._drag_port.is_input else sp
        self._temp.setPath(bezier(a, b) if not self._drag_port.is_input else bezier(b, a))

    def mouseMoveEvent(self, e):
        if self._panning is not None:
            d = e.position() - self._panning
            self._panning = e.position()
            self.horizontalScrollBar().setValue(int(self.horizontalScrollBar().value() - d.x()))
            self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() - d.y()))
            return
        if self._temp is not None:
            self._update_temp(self.mapToScene(e.position().toPoint()))
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._panning is not None:
            self._panning = None
            self.setCursor(Qt.ArrowCursor)
            return
        if self._temp is not None:
            sp = self.mapToScene(e.position().toPoint())
            target = self._port_at(sp)
            src = self._drag_port
            self.scene_.removeItem(self._temp)
            self._temp = None
            self._drag_port = None
            detach, self._detach = getattr(self, "_detach", None), None
            if src is None:
                return
            if target is not None and target.is_input != src.is_input and target.node_item is not src.node_item:
                o, i = (src, target) if not src.is_input else (target, src)
                self.reconnectRequested.emit(detach or "", o.node_item.node_id, o.key, i.node_item.node_id, i.key)
            elif detach:
                self.disconnectRequested.emit([detach])
            elif target is None:
                self.quickAddRequested.emit(src.node_item.node_id, src.key, not src.is_input,
                                            e.globalPosition().toPoint(), sp)
            return
        super().mouseReleaseEvent(e)
        moved = {}
        for nid, it in self.nodes.items():
            before = self._press_pos.get(nid)
            if before is not None and before != it.pos():
                moved[nid] = (it.pos().x(), it.pos().y())
        self._press_pos = {}
        if moved:
            self.nodesMoved.emit(moved)

    def mouseDoubleClickEvent(self, e):
        sp = self.mapToScene(e.position().toPoint())
        if not any(isinstance(it, (NodeItem, PortItem)) for it in self.scene_.items(sp)):
            self.contextRequested.emit("", "", e.globalPosition().toPoint(), sp)
            return
        super().mouseDoubleClickEvent(e)

    def contextMenuEvent(self, e):
        sp = self.mapToScene(e.pos())
        items = [it for it in self.scene_.items(sp) if isinstance(it, (NodeItem, EdgeItem, PortItem))]
        if items:
            return super().contextMenuEvent(e)
        self.contextRequested.emit("", "", e.globalPos(), sp)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            nodes = self.selected_node_ids()
            edges = self.selected_edge_ids()
            if nodes or edges:
                self.deleteRequested.emit(nodes, edges)
                return
        if e.key() == Qt.Key_F and not e.modifiers():
            self.fit()
            return
        if e.key() in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom(1.2)
            return
        if e.key() == Qt.Key_Minus:
            self.zoom(1 / 1.2)
            return
        super().keyPressEvent(e)

    # drag and drop -------------------------------------------------------------
    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.mimeData().hasFormat(MIME):
            payload = json.loads(bytes(e.mimeData().data(MIME)).decode())
            self.dropRequested.emit(payload, self.mapToScene(e.position().toPoint()))
            e.acceptProposedAction()
        else:
            super().dropEvent(e)


# ----------------------------------------------------------------------------
# layout


def auto_layout(project, wf, heights=None) -> dict:
    """Layered layout: rank = longest path from sources, order by barycentre."""
    nodes = wf.nodes
    preds = {n: [] for n in nodes}
    succs = {n: [] for n in nodes}
    for e in wf.edges:
        if e.src in nodes and e.dst in nodes and e.src != e.dst:
            preds[e.dst].append(e.src)
            succs[e.src].append(e.dst)
    rank = {}
    from .codegen import topo_order
    for n in topo_order(wf):
        rank[n.id] = 1 + max([rank.get(p, 0) for p in preds[n.id]] or [-1])
    # pull sources/takes next to their first consumer
    for nid in nodes:
        if not preds[nid] and succs[nid]:
            rank[nid] = max(0, min(rank[s] for s in succs[nid]) - 1)
    layers = {}
    for nid, r in rank.items():
        layers.setdefault(r, []).append(nid)
    order = {}
    for r in sorted(layers):
        ids = layers[r]
        if r == min(layers):
            ids.sort(key=lambda i: (nodes[i].y, nodes[i].x))
        else:
            def bary(i):
                ps = [order[p] for p in preds[i] if p in order]
                return sum(ps) / len(ps) if ps else nodes[i].y / 1000.0
            ids.sort(key=bary)
        for k, i in enumerate(ids):
            order[i] = k
        layers[r] = ids
    pos = {}
    col_w = NODE_W + 110
    for r, ids in layers.items():
        y = 0.0
        for i in ids:
            n = nodes[i]
            h = (heights or {}).get(i) or node_height(len(input_ports(project, wf, n)), len(output_ports(project, wf, n)))
            pos[i] = (r * col_w, y)
            y += h + 40
    # vertically centre each layer
    max_h = max((max(y for _x, y in [pos[i] for i in ids]) for ids in layers.values()), default=0)
    for r, ids in layers.items():
        last = max(pos[i][1] for i in ids)
        off = (max_h - last) / 2
        for i in ids:
            x, y = pos[i]
            pos[i] = (round(x / GRID) * GRID, round((y + off) / GRID) * GRID)
    return pos

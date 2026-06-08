"""Transparent full-screen region-selection overlay.

Drag a rectangle with a live dimensions readout and a magnifier loupe for pixel
precision. Esc cancels. Emits the selected rect in GLOBAL screen coordinates
(logical points; the capture layer multiplies by device scale as needed).

The overlay spans the full virtual desktop so it works across multiple monitors.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QPainter,
    QPen,
    QFont,
    QImage,
)
from PySide6.QtWidgets import QWidget


class RegionOverlay(QWidget):
    region_selected = Signal(QRect)   # global-coordinate rect
    cancelled = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setCursor(Qt.CrossCursor)
        self._origin: Optional[QPoint] = None
        self._cur: Optional[QPoint] = None
        self._screenshot: Optional[QImage] = None
        self._geo = self._virtual_geometry()
        self.setGeometry(self._geo)

    def _virtual_geometry(self) -> QRect:
        geo = QRect()
        for sc in QGuiApplication.screens():
            geo = geo.united(sc.geometry())
        return geo

    def show_overlay(self) -> None:
        # Grab a static screenshot of the whole desktop so the loupe can magnify
        # exact pixels even though the overlay itself is translucent.
        try:
            primary = QGuiApplication.primaryScreen()
            pm = primary.grabWindow(0, self._geo.x(), self._geo.y(),
                                    self._geo.width(), self._geo.height())
            self._screenshot = pm.toImage()
        except Exception:
            self._screenshot = None
        self.showFullScreen()
        self.raise_()
        self.activateWindow()

    # ---- events -----------------------------------------------------------

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.cancelled.emit()
            self.close()

    def mousePressEvent(self, ev):
        self._origin = ev.position().toPoint()
        self._cur = self._origin
        self.update()

    def mouseMoveEvent(self, ev):
        self._cur = ev.position().toPoint()
        self.update()

    def mouseReleaseEvent(self, ev):
        if self._origin is None:
            return
        local = QRect(self._origin, ev.position().toPoint()).normalized()
        # to global coords
        g = QRect(local.topLeft() + self._geo.topLeft(), local.size())
        self.close()
        if g.width() > 2 and g.height() > 2:
            self.region_selected.emit(g)
        else:
            self.cancelled.emit()

    # ---- painting ---------------------------------------------------------

    def paintEvent(self, ev):
        p = QPainter(self)
        # dim everything
        p.fillRect(self.rect(), QColor(0, 0, 0, 110))
        if self._origin and self._cur:
            sel = QRect(self._origin, self._cur).normalized()
            # clear the selection (show-through)
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.fillRect(sel, Qt.transparent)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            # border
            pen = QPen(QColor(0, 180, 255), 2)
            p.setPen(pen)
            p.drawRect(sel)
            self._draw_dimensions(p, sel)
            self._draw_loupe(p)

    def _draw_dimensions(self, p: QPainter, sel: QRect) -> None:
        text = f"{sel.width()} × {sel.height()}"
        font = QFont()
        font.setPixelSize(14)
        font.setBold(True)
        p.setFont(font)
        tx = sel.left()
        ty = sel.top() - 8 if sel.top() > 24 else sel.bottom() + 20
        p.fillRect(tx, ty - 16, len(text) * 9 + 12, 22, QColor(0, 0, 0, 180))
        p.setPen(QColor(255, 255, 255))
        p.drawText(tx + 6, ty, text)

    def _draw_loupe(self, p: QPainter) -> None:
        if self._cur is None or self._screenshot is None:
            return
        size = 120
        zoom = 8
        src = max(2, size // zoom)
        cx, cy = self._cur.x(), self._cur.y()
        sx = cx - src // 2
        sy = cy - src // 2
        patch = self._screenshot.copy(sx, sy, src, src)
        if patch.isNull():
            return
        mag = patch.scaled(size, size, Qt.IgnoreAspectRatio, Qt.FastTransformation)
        lx = cx + 16
        ly = cy + 16
        if lx + size > self.width():
            lx = cx - size - 16
        if ly + size > self.height():
            ly = cy - size - 16
        p.drawImage(QPoint(lx, ly), mag)
        p.setPen(QPen(QColor(0, 180, 255), 2))
        p.setBrush(Qt.NoBrush)
        p.drawRect(lx, ly, size, size)
        # crosshair
        p.setPen(QPen(QColor(255, 80, 80), 1))
        p.drawLine(lx + size // 2, ly, lx + size // 2, ly + size)
        p.drawLine(lx, ly + size // 2, lx + size, ly + size // 2)

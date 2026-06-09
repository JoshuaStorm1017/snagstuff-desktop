"""Annotation primitives for the editor.

Each annotation knows how to draw itself onto a QPainter in IMAGE coordinates,
so export bakes them at native resolution by painting onto the full-resolution
pixmap (see editor.export_image). The on-screen QGraphicsScene mirrors these for
interactive editing, but EXPORT goes through `paint_on` at native pixels — never
a screenshot of the (possibly downscaled) view.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QBrush,
    QImage,
    QPixmap,
)


class Tool(Enum):
    SELECT = "select"
    ARROW = "arrow"
    RECT = "rect"
    ELLIPSE = "ellipse"
    LINE = "line"
    TEXT = "text"
    STEP = "step"          # auto-numbered badge
    HIGHLIGHT = "highlight"
    REDACT = "redact"      # blur / pixelate
    CROP = "crop"


@dataclass
class Style:
    color: Tuple[int, int, int] = (230, 60, 60)
    stroke: int = 4
    font_size: int = 28
    highlight_alpha: int = 90
    redact_block: int = 14  # pixelation block size in image px


def _qpen(style: Style) -> QPen:
    pen = QPen(QColor(*style.color))
    pen.setWidth(style.stroke)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    return pen


@dataclass
class Annotation:
    """Base annotation. Coordinates are in IMAGE pixel space."""

    tool: Tool
    style: Style
    p1: QPointF = field(default_factory=QPointF)
    p2: QPointF = field(default_factory=QPointF)
    text: str = ""
    number: int = 0

    def bounds(self) -> QRectF:
        return QRectF(self.p1, self.p2).normalized()

    def translate(self, dx: float, dy: float) -> None:
        self.p1 = QPointF(self.p1.x() + dx, self.p1.y() + dy)
        self.p2 = QPointF(self.p2.x() + dx, self.p2.y() + dy)

    # ---- rendering ----
    def paint_on(self, painter: QPainter, source: Optional[QImage] = None) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        t = self.tool
        if t == Tool.RECT:
            painter.setPen(_qpen(self.style))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(self.bounds())
        elif t == Tool.ELLIPSE:
            painter.setPen(_qpen(self.style))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(self.bounds())
        elif t == Tool.LINE:
            painter.setPen(_qpen(self.style))
            painter.drawLine(self.p1, self.p2)
        elif t == Tool.ARROW:
            self._paint_arrow(painter)
        elif t == Tool.HIGHLIGHT:
            c = QColor(*self.style.color)
            c.setAlpha(self.style.highlight_alpha)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(c))
            painter.drawRect(self.bounds())
        elif t == Tool.TEXT:
            self._paint_text(painter)
        elif t == Tool.STEP:
            self._paint_step(painter)
        elif t == Tool.REDACT:
            self._paint_redact(painter, source)
        painter.restore()

    def _paint_arrow(self, painter: QPainter) -> None:
        painter.setPen(_qpen(self.style))
        painter.drawLine(self.p1, self.p2)
        angle = math.atan2(self.p2.y() - self.p1.y(), self.p2.x() - self.p1.x())
        head = max(12, self.style.stroke * 4)
        for sign in (+1, -1):
            a = angle + math.pi - sign * math.radians(28)
            hx = self.p2.x() + head * math.cos(a)
            hy = self.p2.y() + head * math.sin(a)
            painter.drawLine(self.p2, QPointF(hx, hy))

    def _paint_text(self, painter: QPainter) -> None:
        font = QFont()
        font.setPixelSize(self.style.font_size)
        painter.setFont(font)
        painter.setPen(QColor(*self.style.color))
        painter.drawText(self.p1, self.text or "")

    def _paint_step(self, painter: QPainter) -> None:
        r = max(16, self.style.font_size)
        center = self.p1
        rect = QRectF(center.x() - r, center.y() - r, 2 * r, 2 * r)
        painter.setBrush(QBrush(QColor(*self.style.color)))
        painter.setPen(QPen(QColor(255, 255, 255), max(2, self.style.stroke // 2)))
        painter.drawEllipse(rect)
        font = QFont()
        font.setPixelSize(int(r * 1.1))
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(rect, Qt.AlignCenter, str(self.number))

    def _paint_redact(self, painter: QPainter, source: Optional[QImage]) -> None:
        rect = self.bounds()
        if source is None:
            painter.setBrush(QBrush(QColor(20, 20, 20)))
            painter.setPen(Qt.NoPen)
            painter.drawRect(rect)
            return
        # Pixelate: copy the region, scale down then up (nearest), draw back.
        ir = rect.toRect()
        ir = ir.intersected(source.rect())
        if ir.width() < 2 or ir.height() < 2:
            return
        block = max(4, self.style.redact_block)
        small_w = max(1, ir.width() // block)
        small_h = max(1, ir.height() // block)
        region = source.copy(ir)
        small = region.scaled(small_w, small_h, Qt.IgnoreAspectRatio, Qt.FastTransformation)
        pix = small.scaled(ir.width(), ir.height(), Qt.IgnoreAspectRatio, Qt.FastTransformation)
        painter.drawImage(ir.topLeft(), pix)

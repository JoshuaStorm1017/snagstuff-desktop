"""Annotation editor widget.

Design notes that satisfy the spec's "export bakes annotations into the PNG at
native resolution":

  * The capture is held as a full-resolution QImage `self._base` (native/Retina
    pixels). The on-screen view may be zoomed/scaled to fit, but ALL annotation
    geometry is stored in IMAGE pixel coordinates.
  * `export_image()` creates a QImage the size of the (cropped) base, paints the
    base, then paints every annotation via `Annotation.paint_on(...)` in image
    coordinates — so the output PNG is at native resolution with annotations
    baked in. Redaction samples the base image directly, so pixelation is real.

Interactive editing uses raw mouse events on a QLabel-like canvas; we keep it
dependency-light (no QGraphicsScene) so the image<->screen transform is a single
explicit scale factor, which keeps the native-resolution export trivially
correct.
"""

from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QImage,
    QPainter,
    QPixmap,
)
from PySide6.QtWidgets import (
    QInputDialog,
    QWidget,
)

from .items import Annotation, Style, Tool


class EditorCanvas(QWidget):
    """The drawable canvas. Emits `changed` when annotations mutate."""

    changed = Signal()

    def __init__(self, base: QImage, parent=None):
        super().__init__(parent)
        self._base = base
        self._crop: Optional[QRect] = None  # crop rect in image coords
        self.annotations: List[Annotation] = []
        self._redo: List[Annotation] = []
        self.tool = Tool.SELECT
        self.style = Style()
        self._step_counter = 0

        self._dragging: Optional[Annotation] = None
        self._moving: Optional[Annotation] = None
        self._move_last: Optional[QPointF] = None
        self._selected: Optional[Annotation] = None
        self._pending_crop: Optional[QRectF] = None

        self.setMouseTracking(True)
        self.setMinimumSize(320, 240)
        self._fit_scale = 1.0

    # ---- geometry helpers -------------------------------------------------

    def _eff_base_rect(self) -> QRect:
        return self._crop if self._crop is not None else self._base.rect()

    def _scale(self) -> float:
        br = self._eff_base_rect()
        if br.width() == 0 or br.height() == 0:
            return 1.0
        sw = self.width() / br.width()
        sh = self.height() / br.height()
        return min(sw, sh, 4.0)

    def _img_offset(self) -> QPointF:
        br = self._eff_base_rect()
        s = self._scale()
        dx = (self.width() - br.width() * s) / 2
        dy = (self.height() - br.height() * s) / 2
        return QPointF(dx, dy)

    def to_image(self, pt: QPoint) -> QPointF:
        s = self._scale()
        off = self._img_offset()
        br = self._eff_base_rect()
        ix = (pt.x() - off.x()) / s + br.left()
        iy = (pt.y() - off.y()) / s + br.top()
        return QPointF(ix, iy)

    # ---- tool / style API -------------------------------------------------

    def set_tool(self, tool: Tool) -> None:
        self.tool = tool
        self._selected = None
        self.update()

    def set_color(self, rgb) -> None:
        self.style.color = rgb
        if self._selected:
            self._selected.style.color = rgb
            self.changed.emit()
        self.update()

    def set_stroke(self, width: int) -> None:
        self.style.stroke = width
        if self._selected:
            self._selected.style.stroke = width
            self.changed.emit()
        self.update()

    # ---- undo / redo ------------------------------------------------------

    def undo(self) -> None:
        if self.annotations:
            ann = self.annotations.pop()
            if ann.tool == Tool.STEP:
                self._step_counter = max(0, self._step_counter - 1)
            self._redo.append(ann)
            self.changed.emit()
            self.update()

    def redo(self) -> None:
        if self._redo:
            ann = self._redo.pop()
            if ann.tool == Tool.STEP:
                self._step_counter += 1
            self.annotations.append(ann)
            self.changed.emit()
            self.update()

    def delete_selected(self) -> None:
        if self._selected and self._selected in self.annotations:
            self.annotations.remove(self._selected)
            self._selected = None
            self.changed.emit()
            self.update()

    def apply_crop(self) -> None:
        if self._pending_crop is not None:
            r = self._pending_crop.toRect().intersected(self._base.rect())
            if r.width() > 8 and r.height() > 8:
                self._crop = r
            self._pending_crop = None
            self.changed.emit()
            self.update()

    # ---- mouse ------------------------------------------------------------

    def mousePressEvent(self, ev):
        ipt = self.to_image(ev.position().toPoint())
        if self.tool == Tool.SELECT:
            self._selected = self._hit_test(ipt)
            if self._selected:
                self._moving = self._selected
                self._move_last = ipt
            self.update()
            return
        if self.tool == Tool.TEXT:
            text, ok = QInputDialog.getText(self, "Text", "Enter text:")
            if ok and text:
                ann = Annotation(Tool.TEXT, Style(**vars(self.style)), p1=ipt, text=text)
                self._commit(ann)
            return
        if self.tool == Tool.STEP:
            self._step_counter += 1
            ann = Annotation(Tool.STEP, Style(**vars(self.style)), p1=ipt,
                             number=self._step_counter)
            self._commit(ann)
            return
        # drag-based tools
        self._dragging = Annotation(self.tool, Style(**vars(self.style)),
                                    p1=ipt, p2=ipt)

    def mouseMoveEvent(self, ev):
        ipt = self.to_image(ev.position().toPoint())
        if self._dragging is not None:
            self._dragging.p2 = ipt
            self.update()
        elif self._moving is not None and self._move_last is not None:
            dx = ipt.x() - self._move_last.x()
            dy = ipt.y() - self._move_last.y()
            self._moving.translate(dx, dy)
            self._move_last = ipt
            self.update()

    def mouseReleaseEvent(self, ev):
        if self._dragging is not None:
            if self.tool == Tool.CROP:
                self._pending_crop = self._dragging.bounds()
                self._dragging = None
                self.update()
                return
            # discard zero-size drags
            b = self._dragging.bounds()
            if b.width() >= 3 or b.height() >= 3 or self.tool == Tool.LINE:
                self._commit(self._dragging)
            self._dragging = None
            self.update()
        if self._moving is not None:
            self._moving = None
            self._move_last = None
            self.changed.emit()

    def _commit(self, ann: Annotation) -> None:
        self.annotations.append(ann)
        self._redo.clear()
        self.changed.emit()
        self.update()

    def _hit_test(self, ipt: QPointF) -> Optional[Annotation]:
        for ann in reversed(self.annotations):
            b = ann.bounds().adjusted(-8, -8, 8, 8)
            if ann.tool in (Tool.TEXT, Tool.STEP):
                r = max(20, ann.style.font_size)
                b = QRectF(ann.p1.x() - r, ann.p1.y() - r, 2 * r, 2 * r)
            if b.contains(ipt):
                return ann
        return None

    # ---- painting ---------------------------------------------------------

    def paintEvent(self, ev):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(30, 30, 34))
        s = self._scale()
        off = self._img_offset()
        br = self._eff_base_rect()

        painter.translate(off)
        painter.scale(s, s)
        painter.translate(-br.left(), -br.top())

        # base image (cropped region)
        painter.drawImage(br.topLeft(), self._base, br)

        for ann in self.annotations:
            ann.paint_on(painter, self._base)
        if self._dragging is not None:
            self._dragging.paint_on(painter, self._base)
        if self._pending_crop is not None:
            painter.setPen(QColor(255, 255, 0))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(self._pending_crop)
        if self._selected is not None:
            painter.setPen(QColor(0, 180, 255))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(self._selected.bounds().adjusted(-3, -3, 3, 3))

    # ---- export -----------------------------------------------------------

    def export_image(self) -> QImage:
        """Bake annotations into a native-resolution QImage (cropped if set)."""
        br = self._eff_base_rect()
        out = QImage(br.width(), br.height(), QImage.Format_RGBA8888)
        out.fill(QColor(0, 0, 0, 0))
        painter = QPainter(out)
        # draw base (cropped) at 0,0
        painter.drawImage(QPoint(0, 0), self._base, br)
        # annotations are in base-image coords; shift so crop origin -> 0,0
        painter.translate(-br.left(), -br.top())
        # Use a snapshot of the base (already-cropped pixels) for redaction
        # sampling so pixelation reflects the real underlying image.
        for ann in self.annotations:
            ann.paint_on(painter, self._base)
        painter.end()
        return out

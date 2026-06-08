"""Exercise the editor's export path headlessly (offscreen Qt).

Proves the spec's acceptance criterion #4: annotations are baked into the output
PNG at NATIVE resolution. We:
  * build a base QImage of a known size,
  * add several annotations (box, arrow, step badge, redaction, crop),
  * call EditorCanvas.export_image() (the real export code path),
  * assert the exported image is the native (cropped) size and that pixels
    actually changed where annotations were drawn — i.e. they were baked in.

Run with the offscreen platform:
    QT_QPA_PLATFORM=offscreen python -m pytest tests/test_editor_export.py -v
"""

from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage
from PySide6.QtCore import QPointF, QRectF

from scrollsnap.editor.editor import EditorCanvas
from scrollsnap.editor.items import Annotation, Style, Tool
from scrollsnap.imageutil import qimage_to_ndarray

_app = QApplication.instance() or QApplication([])


def _make_base(w=400, h=300) -> QImage:
    arr = np.full((h, w, 3), 200, np.uint8)  # light grey
    arr[:, :, 1] = 180
    img = QImage(np.ascontiguousarray(arr).data, w, h, 3 * w, QImage.Format_RGB888)
    return img.copy()


def test_export_native_resolution_and_baked():
    base = _make_base(400, 300)
    canvas = EditorCanvas(base)

    red = Style(color=(255, 0, 0), stroke=6)
    # box near top-left
    canvas.annotations.append(
        Annotation(Tool.RECT, red, p1=QPointF(20, 20), p2=QPointF(120, 100))
    )
    # arrow
    canvas.annotations.append(
        Annotation(Tool.ARROW, red, p1=QPointF(150, 40), p2=QPointF(260, 150))
    )
    # step badge
    canvas.annotations.append(
        Annotation(Tool.STEP, Style(color=(0, 120, 255), font_size=30),
                   p1=QPointF(320, 60), number=1)
    )
    # redaction over a region
    canvas.annotations.append(
        Annotation(Tool.REDACT, Style(redact_block=10),
                   p1=QPointF(40, 200), p2=QPointF(200, 260))
    )

    out = canvas.export_image()
    # Native resolution: no crop yet => same size as base.
    assert out.width() == 400 and out.height() == 300, (
        f"expected 400x300, got {out.width()}x{out.height()}"
    )

    arr = qimage_to_ndarray(out)  # (300,400,4)
    # The box border should have introduced red pixels near (20,20).
    region = arr[18:103, 18:123, :3].astype(np.int16)
    red_px = np.sum((region[:, :, 0] > 180) & (region[:, :, 1] < 80) & (region[:, :, 2] < 80))
    assert red_px > 50, f"box not baked in (red pixels={red_px})"

    # Step badge: blue circle near (320,60).
    badge = arr[30:91, 290:351, :3].astype(np.int16)
    blue_px = np.sum((badge[:, :, 2] > 180) & (badge[:, :, 0] < 100))
    assert blue_px > 80, f"step badge not baked in (blue pixels={blue_px})"


def test_export_after_crop_is_cropped_native():
    base = _make_base(400, 300)
    canvas = EditorCanvas(base)
    # crop to a 200x150 region
    canvas._pending_crop = QRectF(50, 40, 200, 150)
    canvas.apply_crop()
    # add an annotation inside the cropped area
    canvas.annotations.append(
        Annotation(Tool.RECT, Style(color=(255, 0, 0), stroke=5),
                   p1=QPointF(70, 60), p2=QPointF(180, 140))
    )
    out = canvas.export_image()
    assert out.width() == 200 and out.height() == 150, (
        f"crop export size wrong: {out.width()}x{out.height()}"
    )
    arr = qimage_to_ndarray(out)
    red_px = np.sum((arr[:, :, 0] > 180) & (arr[:, :, 1] < 80) & (arr[:, :, 2] < 80))
    assert red_px > 50, "annotation not baked into cropped export"


if __name__ == "__main__":
    test_export_native_resolution_and_baked()
    test_export_after_crop_is_cropped_native()
    print("EDITOR EXPORT CHECKS PASSED (native-resolution bake + crop verified)")

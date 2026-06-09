"""Editor window: toolbar of annotation tools + canvas + copy/save actions."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from ..config import AppConfig
from ..editor.editor import EditorCanvas
from ..editor.items import Tool
from ..imageutil import encode_png, qimage_to_ndarray
from .. import platform as osglue


_TOOLS = [
    ("Select", Tool.SELECT),
    ("Arrow", Tool.ARROW),
    ("Box", Tool.RECT),
    ("Ellipse", Tool.ELLIPSE),
    ("Line", Tool.LINE),
    ("Text", Tool.TEXT),
    ("Step #", Tool.STEP),
    ("Highlight", Tool.HIGHLIGHT),
    ("Redact", Tool.REDACT),
    ("Crop", Tool.CROP),
]


class EditorWindow(QMainWindow):
    def __init__(self, image: QImage, config: AppConfig, parent=None):
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("ScrollSnap — Editor")
        self.resize(1000, 760)

        self.canvas = EditorCanvas(image)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.canvas)

        central = QWidget()
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self._build_toolbar())
        v.addWidget(scroll, 1)
        v.addWidget(self._build_actionbar())
        self.setCentralWidget(central)
        self._apply_dark()

    # ---- UI builders ------------------------------------------------------

    def _build_toolbar(self) -> QWidget:
        bar = QWidget()
        h = QHBoxLayout(bar)
        h.setContentsMargins(8, 6, 8, 6)
        for label, tool in _TOOLS:
            b = QPushButton(label)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, t=tool, btn=b: self._pick_tool(t, btn))
            h.addWidget(b)
            if tool == Tool.SELECT:
                b.setChecked(True)
        self._tool_buttons = bar.findChildren(QPushButton)

        h.addStretch(1)

        self._color_btn = QPushButton("Color")
        self._color_btn.clicked.connect(self._pick_color)
        h.addWidget(self._color_btn)

        self._stroke = QComboBox()
        for w in (2, 3, 4, 6, 8, 12):
            self._stroke.addItem(f"{w}px", w)
        self._stroke.setCurrentIndex(2)
        self._stroke.currentIndexChanged.connect(
            lambda: self.canvas.set_stroke(self._stroke.currentData())
        )
        h.addWidget(self._stroke)

        undo = QPushButton("Undo")
        undo.clicked.connect(self.canvas.undo)
        redo = QPushButton("Redo")
        redo.clicked.connect(self.canvas.redo)
        delete = QPushButton("Delete")
        delete.clicked.connect(self.canvas.delete_selected)
        crop_apply = QPushButton("Apply Crop")
        crop_apply.clicked.connect(self.canvas.apply_crop)
        for b in (undo, redo, delete, crop_apply):
            h.addWidget(b)
        self._set_color_swatch()
        return bar

    def _build_actionbar(self) -> QWidget:
        bar = QWidget()
        h = QHBoxLayout(bar)
        h.setContentsMargins(8, 6, 8, 8)
        self._status = QLabel("")
        h.addWidget(self._status)
        h.addStretch(1)
        copy = QPushButton("Copy to Clipboard")
        copy.clicked.connect(self._copy)
        save = QPushButton("Save PNG")
        save.clicked.connect(self._save)
        save_as = QPushButton("Save As…")
        save_as.clicked.connect(self._save_as)
        for b in (copy, save, save_as):
            b.setMinimumHeight(34)
            h.addWidget(b)
        return bar

    # ---- tool handling ----------------------------------------------------

    def _pick_tool(self, tool: Tool, btn) -> None:
        for b in self._tool_buttons:
            if b is not btn and b.isCheckable():
                b.setChecked(False)
        btn.setChecked(True)
        self.canvas.set_tool(tool)

    def _pick_color(self) -> None:
        c = QColorDialog.getColor()
        if c.isValid():
            self.canvas.set_color((c.red(), c.green(), c.blue()))
            self._set_color_swatch()

    def _set_color_swatch(self) -> None:
        r, g, b = self.canvas.style.color
        self._color_btn.setStyleSheet(
            f"background-color: rgb({r},{g},{b}); color: white; padding:4px 10px;"
        )

    # ---- export -----------------------------------------------------------

    def _baked_ndarray(self) -> np.ndarray:
        qimg = self.canvas.export_image()
        return qimage_to_ndarray(qimg)

    def _copy(self) -> None:
        arr = self._baked_ndarray()
        png = encode_png(arr)
        if osglue.copy_png_to_clipboard(png):
            self._status.setText("Copied to clipboard.")
        else:
            QMessageBox.information(
                self, "Clipboard",
                "Image clipboard isn't available on this platform (needs macOS "
                "+ pyobjc, or Windows + pywin32). Use Save instead.",
            )

    def _timestamp_name(self) -> str:
        return datetime.now().strftime("scrollsnap-%Y%m%d-%H%M%S.png")

    def _save(self) -> None:
        arr = self._baked_ndarray()
        folder = self.config.ensure_save_dir()
        path = folder / self._timestamp_name()
        from ..imageutil import save_png
        save_png(arr, path)
        self._status.setText(f"Saved → {path}")

    def _save_as(self) -> None:
        arr = self._baked_ndarray()
        default = str(self.config.ensure_save_dir() / self._timestamp_name())
        path, _ = QFileDialog.getSaveFileName(self, "Save PNG", default, "PNG (*.png)")
        if path:
            from ..imageutil import save_png
            save_png(arr, path)
            self._status.setText(f"Saved → {path}")

    def _apply_dark(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QWidget { background-color: #1e1e22; color: #ddd; }
            QPushButton { background:#2c2c33; border:1px solid #3a3a42;
                          border-radius:6px; padding:6px 10px; }
            QPushButton:checked { background:#3a6ea5; border-color:#4a8ec5; }
            QPushButton:hover { background:#3a3a44; }
            QComboBox { background:#2c2c33; border:1px solid #3a3a42;
                        border-radius:6px; padding:4px; }
            QLabel { color:#bbb; }
            """
        )

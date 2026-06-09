"""Main window — capture modes, settings, hotkeys, and the scroll-capture flow.

Threading model: capture/grab/scroll work runs on a worker QThread so the Qt
event loop stays responsive and the "capturing… frame N" progress updates live.
The overlay and editor run on the GUI thread.
"""

from __future__ import annotations

from typing import Optional

import numpy as np

from PySide6.QtCore import QObject, QRect, Qt, QThread, Signal, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
    QInputDialog,
)

from ..config import AppConfig
from ..capture import screen as screen_cap
from ..capture.scrolling import (
    Region,
    ScrollCaptureSettings,
    auto_scroll_capture,
    manual_panoramic_capture,
)
from ..capture.inputs import default_grab, default_scroll
from ..imageutil import ndarray_to_qimage, rgba_to_rgb
from .. import platform as osglue
from .overlay import RegionOverlay
from .editor_window import EditorWindow


# --------------------------------------------------------------------------- #
# Worker for scrolling capture (runs off the GUI thread)
# --------------------------------------------------------------------------- #

class ScrollWorker(QObject):
    progress = Signal(int, int)        # frame_index, stitched_height
    finished = Signal(object)          # StitchResult
    failed = Signal(str)

    def __init__(self, region: Region, settings: ScrollCaptureSettings,
                 mode: str, scroll_point=None):
        super().__init__()
        self.region = region
        self.settings = settings
        self.mode = mode
        self.scroll_point = scroll_point or (
            region.left + region.width // 2,
            region.top + region.height // 2,
        )
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            def on_prog(i, h):
                self.progress.emit(i, h)

            if self.mode == "auto":
                res = auto_scroll_capture(
                    self.region, self.scroll_point,
                    grab=default_grab, scroll=default_scroll,
                    settings=self.settings, on_progress=on_prog,
                    should_cancel=lambda: self._cancel,
                )
            else:
                res = manual_panoramic_capture(
                    self.region, grab=default_grab, settings=self.settings,
                    on_progress=on_prog, should_stop=lambda: self._cancel,
                )
            self.finished.emit(res)
        except Exception as e:  # pragma: no cover - runtime guard
            self.failed.emit(str(e))


# --------------------------------------------------------------------------- #
# Main window
# --------------------------------------------------------------------------- #

class MainWindow(QMainWindow):
    def __init__(self, config: AppConfig):
        super().__init__()
        self.config = config
        self.setWindowTitle("ScrollSnap Desktop")
        self.resize(440, 540)
        self._overlay: Optional[RegionOverlay] = None
        self._editor: Optional[EditorWindow] = None
        self._thread: Optional[QThread] = None
        self._worker: Optional[ScrollWorker] = None
        self._progress: Optional[QProgressDialog] = None

        self._build_ui()
        self._apply_dark()
        QTimer.singleShot(300, self._check_permission)

    # ---- UI ---------------------------------------------------------------

    def _build_ui(self):
        central = QWidget()
        v = QVBoxLayout(central)
        v.setContentsMargins(18, 18, 18, 18)
        v.setSpacing(10)

        title = QLabel("ScrollSnap Desktop")
        title.setStyleSheet("font-size:20px; font-weight:700; color:#fff;")
        v.addWidget(title)
        sub = QLabel("Local screen capture · scrolling stitch · annotate")
        sub.setStyleSheet("color:#888;")
        v.addWidget(sub)

        self._perm_label = QLabel("")
        self._perm_label.setWordWrap(True)
        self._perm_label.setStyleSheet("color:#e0a030;")
        v.addWidget(self._perm_label)

        for text, slot, hint in [
            ("⤓  Scrolling Capture (Auto)", self.capture_scroll_auto,
             "Pick a scrollable region; auto-scrolls and stitches."),
            ("⤓  Scrolling Capture (Manual)", self.capture_scroll_manual,
             "Pick a region; you scroll, it stitches. Stop hotkey."),
            ("▭  Region Capture", self.capture_region, "Drag a rectangle."),
            ("◳  Window Capture", self.capture_window, "Pick a window."),
            ("⛶  Full-Screen Capture", self.capture_fullscreen, "Whole display."),
        ]:
            btn = QPushButton(text)
            btn.setMinimumHeight(46)
            btn.clicked.connect(slot)
            btn.setToolTip(hint)
            v.addWidget(btn)

        v.addSpacing(8)
        v.addWidget(self._build_settings())
        v.addStretch(1)

        hk = self.config.hotkeys
        hkl = QLabel(
            "Hotkeys:  "
            f"Scroll {hk.scrolling} · Region {hk.region} · "
            f"Window {hk.window} · Full {hk.fullscreen} · Stop {hk.stop_capture}"
        )
        hkl.setWordWrap(True)
        hkl.setStyleSheet("color:#777; font-size:11px;")
        v.addWidget(hkl)

        self.setCentralWidget(central)

    def _build_settings(self) -> QWidget:
        box = QWidget()
        g = QVBoxLayout(box)
        g.setContentsMargins(0, 0, 0, 0)

        row = QHBoxLayout()
        row.addWidget(QLabel("Save folder:"))
        self._folder_edit = QLineEdit(self.config.save_dir)
        self._folder_edit.editingFinished.connect(self._save_folder_changed)
        row.addWidget(self._folder_edit, 1)
        browse = QPushButton("…")
        browse.setFixedWidth(32)
        browse.clicked.connect(self._browse_folder)
        row.addWidget(browse)
        g.addLayout(row)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Auto scroll step:"))
        self._step_spin = QSpinBox()
        self._step_spin.setRange(1, 20)
        self._step_spin.setValue(self.config.auto_scroll_step)
        self._step_spin.valueChanged.connect(self._settings_changed)
        row2.addWidget(self._step_spin)
        row2.addWidget(QLabel("Retina:"))
        self._retina = QComboBox()
        self._retina.addItems(["auto", "downscale"])
        self._retina.setCurrentText(self.config.retina_mode)
        self._retina.currentTextChanged.connect(self._settings_changed)
        row2.addWidget(self._retina)
        row2.addStretch(1)
        g.addLayout(row2)
        return box

    # ---- settings persistence --------------------------------------------

    def _save_folder_changed(self):
        self.config.save_dir = self._folder_edit.text()
        self.config.save()

    def _browse_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Save folder", self.config.save_dir)
        if d:
            self._folder_edit.setText(d)
            self._save_folder_changed()

    def _settings_changed(self, *_):
        self.config.auto_scroll_step = self._step_spin.value()
        self.config.retina_mode = self._retina.currentText()
        self.config.save()

    # ---- permission -------------------------------------------------------

    def _check_permission(self):
        ok = osglue.has_screen_recording_permission()
        if ok is False:
            self._perm_label.setText(
                "⚠ Screen Recording permission appears DISABLED.\n"
                + osglue.PERMISSION_INSTRUCTIONS
            )
            osglue.request_screen_recording_permission()
        elif ok is None and osglue.IS_MAC:
            self._perm_label.setText(
                "Could not verify Screen Recording permission. If captures are "
                "blank, enable it in System Settings → Privacy & Security."
            )
        else:
            self._perm_label.setText("")

    # ---- capture flows ----------------------------------------------------

    def _open_editor(self, arr: np.ndarray):
        if arr is None:
            QMessageBox.warning(
                self, "Capture failed",
                "No image captured. Check Screen Recording permission, or the "
                "window may be protected (DRM/secure).",
            )
            return
        rgb = rgba_to_rgb(arr) if arr.ndim == 3 and arr.shape[2] == 4 else arr
        qimg = ndarray_to_qimage(np.ascontiguousarray(rgb))
        self._editor = EditorWindow(qimg, self.config)
        self._editor.show()

    def capture_region(self):
        self._overlay = RegionOverlay()
        self._overlay.region_selected.connect(self._on_region_for_grab)
        self._overlay.cancelled.connect(lambda: None)
        self.hide()
        QTimer.singleShot(150, self._overlay.show_overlay)
        self._overlay.destroyed.connect(self.show)

    def _on_region_for_grab(self, rect: QRect):
        self.show()
        arr = screen_cap.grab_rect(rect.x(), rect.y(), rect.width(), rect.height())
        self._open_editor(arr)

    def capture_fullscreen(self):
        mons = screen_cap.list_monitors()
        if not mons:
            arr = screen_cap.grab_monitor(1)
            self._open_editor(arr)
            return
        if len(mons) > 2:
            labels = [m.label for m in mons]
            choice, ok = QInputDialog.getItem(
                self, "Display", "Capture which display?", labels, 0, False
            )
            if not ok:
                return
            idx = mons[labels.index(choice)].index
        else:
            idx = 1
        arr = screen_cap.grab_monitor(idx)
        self._open_editor(arr)

    def capture_window(self):
        wins = osglue.list_windows()
        if not wins:
            QMessageBox.information(
                self, "Window capture",
                "Window enumeration isn't available on this platform "
                "(needs macOS + pyobjc, or Windows + pywin32). Use Region or "
                "Full-Screen capture instead.",
            )
            return
        labels = [w.label for w in wins]
        choice, ok = QInputDialog.getItem(
            self, "Pick window", "Capture which window?", labels, 0, False
        )
        if not ok:
            return
        win = wins[labels.index(choice)]
        arr = osglue.capture_window(win.window_id)
        self._open_editor(arr)

    # ---- scrolling capture ------------------------------------------------

    def capture_scroll_auto(self):
        self._start_scroll_capture("auto")

    def capture_scroll_manual(self):
        self._start_scroll_capture("manual")

    def _start_scroll_capture(self, mode: str):
        self._overlay = RegionOverlay()
        self._overlay.cancelled.connect(lambda: None)
        self._overlay.region_selected.connect(
            lambda rect: self._run_scroll(rect, mode)
        )
        self.hide()
        QTimer.singleShot(150, self._overlay.show_overlay)

    def _run_scroll(self, rect: QRect, mode: str):
        self.show()
        region = Region(rect.x(), rect.y(), rect.width(), rect.height())
        settings = ScrollCaptureSettings(
            scroll_step_clicks=self.config.auto_scroll_step,
            frame_delay=self.config.auto_scroll_delay,
            max_frames=self.config.auto_scroll_max_frames,
        )

        self._progress = QProgressDialog(
            "Capturing… frame 0", "Stop", 0, 0, self
        )
        self._progress.setWindowModality(Qt.WindowModal)
        self._progress.setMinimumDuration(0)
        self._progress.setValue(0)

        self._thread = QThread()
        self._worker = ScrollWorker(region, settings, mode)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self._on_scroll_progress)
        self._worker.finished.connect(self._on_scroll_finished)
        self._worker.failed.connect(self._on_scroll_failed)
        self._progress.canceled.connect(self._worker.cancel)
        self._thread.start()

    def _on_scroll_progress(self, frame_index: int, height: int):
        if self._progress:
            self._progress.setLabelText(
                f"Capturing… frame {frame_index}  (stitched {height}px)"
            )

    def _on_scroll_finished(self, result):
        if self._progress:
            self._progress.close()
        self._teardown_thread()
        warn = ""
        if result.hit_height_cap:
            warn = "\n(Reached max height cap — output truncated.)"
        if result.warnings:
            warn += "\n" + "\n".join(result.warnings[:4])
        if warn:
            QMessageBox.information(self, "Scroll capture", "Done." + warn)
        self._open_editor(result.image)

    def _on_scroll_failed(self, msg: str):
        if self._progress:
            self._progress.close()
        self._teardown_thread()
        QMessageBox.warning(self, "Scroll capture failed", msg)

    def _teardown_thread(self):
        if self._thread:
            self._thread.quit()
            self._thread.wait(2000)
            self._thread = None
            self._worker = None

    # ---- theme ------------------------------------------------------------

    def _apply_dark(self):
        self.setStyleSheet(
            """
            QMainWindow, QWidget { background-color:#17171b; color:#ddd; }
            QPushButton { background:#2a2a31; border:1px solid #3a3a42;
                          border-radius:8px; padding:8px 12px; text-align:left;
                          font-size:14px; }
            QPushButton:hover { background:#34343d; border-color:#4a8ec5; }
            QLineEdit, QSpinBox, QComboBox {
                background:#222228; border:1px solid #3a3a42; border-radius:6px;
                padding:4px; color:#ddd; }
            QLabel { color:#bbb; }
            """
        )

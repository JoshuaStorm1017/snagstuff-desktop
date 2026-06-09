"""Global hotkeys via pynput, marshalled onto the Qt thread.

pynput's listener runs on its own thread; we must NOT touch Qt widgets from
there. So each hotkey emits a Qt signal (queued connection) that the GUI thread
handles. On macOS, global hotkeys also require Accessibility/Input Monitoring
permission — documented in the README.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QObject, Signal

from ..config import HotkeyConfig


class HotkeyManager(QObject):
    region = Signal()
    window = Signal()
    fullscreen = Signal()
    scrolling = Signal()
    stop_capture = Signal()

    def __init__(self, cfg: HotkeyConfig):
        super().__init__()
        self.cfg = cfg
        self._listener = None

    def start(self) -> bool:
        try:
            from pynput import keyboard
        except Exception:
            return False
        mapping = {
            self.cfg.region: self.region.emit,
            self.cfg.window: self.window.emit,
            self.cfg.fullscreen: self.fullscreen.emit,
            self.cfg.scrolling: self.scrolling.emit,
            self.cfg.stop_capture: self.stop_capture.emit,
        }
        try:
            self._listener = keyboard.GlobalHotKeys(mapping)
            self._listener.start()
            return True
        except Exception:
            self._listener = None
            return False

    def stop(self):
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None

"""Application entry point.  Run with:  python -m scrollsnap"""

from __future__ import annotations

import sys

from .config import AppConfig


def main() -> int:
    # Import Qt lazily so non-GUI tooling (the stitch harness, CI) can import the
    # rest of the package without a display / PySide6 installed.
    from PySide6.QtWidgets import QApplication

    config = AppConfig.load()
    config.ensure_save_dir()

    app = QApplication(sys.argv)
    app.setApplicationName("ScrollSnap Desktop")

    from .ui.main_window import MainWindow
    from .ui.hotkeys import HotkeyManager

    win = MainWindow(config)
    win.show()

    # Global hotkeys (best-effort; needs Accessibility permission on macOS).
    hotkeys = HotkeyManager(config.hotkeys)
    hotkeys.region.connect(win.capture_region)
    hotkeys.window.connect(win.capture_window)
    hotkeys.fullscreen.connect(win.capture_fullscreen)
    hotkeys.scrolling.connect(win.capture_scroll_auto)
    hotkeys.stop_capture.connect(
        lambda: win._worker.cancel() if win._worker else None
    )
    hotkeys.start()

    try:
        return app.exec()
    finally:
        hotkeys.stop()


if __name__ == "__main__":
    raise SystemExit(main())

"""Cross-platform OS glue — the clean abstraction layer.

ScrollSnap's core (stitch engine, mss screen/region grabs, cv2/numpy, PySide6,
pynput, pyautogui) is already portable. A handful of capabilities are
OS-specific, and they all live behind THIS package:

  * Window enumeration + per-window capture
  * Image clipboard (copy a PNG as a real image)
  * Screen-capture permission preflight (macOS only; a no-op elsewhere)

This module picks the right backend for the current OS at import time and
re-exports a single, stable, function-level API:

    from scrollsnap import platform
    platform.list_windows()
    platform.capture_window(window_id)
    platform.copy_png_to_clipboard(png_bytes)
    platform.has_screen_recording_permission()
    platform.request_screen_recording_permission()
    platform.PERMISSION_INSTRUCTIONS
    platform.WindowInfo
    platform.IS_MAC / IS_WINDOWS / IS_LINUX
    platform.backend_name()

Selection rules:
  * darwin  -> platform.macos      (Quartz + NSPasteboard)        [unchanged]
  * win32   -> platform.windows    (pywin32 win32gui/PrintWindow + win32clipboard)
  * else    -> platform.base       (graceful no-op fallback, e.g. Linux)

Every backend exposes the SAME names, so callers never branch on OS. Each
backend is also import-safe: if its native deps are missing it degrades to
feature-absent (functions return safe fallbacks) instead of raising at import.

Backwards compatibility: the historic call sites did ``from ..platform import
macos`` and used ``macos.<fn>``. That still works — `macos` is a real submodule
— but new code should import from the package facade so it stays OS-agnostic.
"""

from __future__ import annotations

import sys
from typing import List, Optional

# WindowInfo is a plain dataclass with no OS deps; define it once here and have
# every backend reuse it so the type is identical regardless of platform.
from .base import WindowInfo  # noqa: F401  (re-exported)

IS_MAC = sys.platform == "darwin"
IS_WINDOWS = sys.platform.startswith("win")
IS_LINUX = sys.platform.startswith("linux")


# --------------------------------------------------------------------------- #
# Backend selection
# --------------------------------------------------------------------------- #

# Import every backend module that can exist on this interpreter. Each is
# import-safe on every OS (native imports are guarded internally), so importing
# `macos` on Windows or `windows` on macOS does not raise — it just yields a
# feature-absent module. We still only WIRE UP the one matching the OS.
from . import base as _base  # noqa: E402

if IS_MAC:
    from . import macos as _backend  # noqa: E402
    _BACKEND_NAME = "macos"
elif IS_WINDOWS:
    from . import windows as _backend  # noqa: E402
    _BACKEND_NAME = "windows"
else:
    _backend = _base
    _BACKEND_NAME = "fallback"


def backend_name() -> str:
    """Name of the active platform backend ('macos' | 'windows' | 'fallback')."""
    return _BACKEND_NAME


# --------------------------------------------------------------------------- #
# Permission preflight (meaningful on macOS only)
# --------------------------------------------------------------------------- #

PERMISSION_INSTRUCTIONS: str = getattr(_backend, "PERMISSION_INSTRUCTIONS", "")


def has_screen_recording_permission() -> Optional[bool]:
    """Tri-state screen-capture permission check.

    True/False where it can be determined; None when not applicable or unknown.
    On Windows/Linux there is no per-app screen-recording gate, so this returns
    None (callers treat None as 'do not show a permission warning').
    """
    fn = getattr(_backend, "has_screen_recording_permission", None)
    return fn() if fn else None


def request_screen_recording_permission() -> None:
    """Trigger the OS permission prompt (macOS first-run only). No-op elsewhere."""
    fn = getattr(_backend, "request_screen_recording_permission", None)
    if fn:
        fn()


# --------------------------------------------------------------------------- #
# Window enumeration & per-window capture
# --------------------------------------------------------------------------- #

def list_windows() -> List[WindowInfo]:
    """On-screen top-level windows, front-to-back. Empty list if unsupported."""
    fn = getattr(_backend, "list_windows", None)
    return fn() if fn else []


def capture_window(window_id: int):
    """Capture a single window by id -> ndarray, or None on failure/unsupported."""
    fn = getattr(_backend, "capture_window", None)
    return fn(window_id) if fn else None


def capture_rect(x: int, y: int, w: int, h: int):
    """OS-native rectangle capture (alt to mss). None if unsupported."""
    fn = getattr(_backend, "capture_rect", None)
    return fn(x, y, w, h) if fn else None


# --------------------------------------------------------------------------- #
# Image clipboard
# --------------------------------------------------------------------------- #

def copy_png_to_clipboard(png_bytes: bytes) -> bool:
    """Place PNG bytes on the clipboard as an image. False if unsupported."""
    fn = getattr(_backend, "copy_png_to_clipboard", None)
    return bool(fn(png_bytes)) if fn else False


# --------------------------------------------------------------------------- #
# DPI / device-pixel scale
# --------------------------------------------------------------------------- #

def detect_scale(monitor_index: int = 1) -> float:
    """Device-pixel scale of a display (2.0 on mac Retina). Best-effort, 1.0
    fallback. Implemented per-backend; defaults to 1.0 when not provided."""
    fn = getattr(_backend, "detect_scale", None)
    if fn:
        try:
            return float(fn(monitor_index))
        except Exception:
            return 1.0
    return 1.0


__all__ = [
    "WindowInfo",
    "IS_MAC",
    "IS_WINDOWS",
    "IS_LINUX",
    "backend_name",
    "PERMISSION_INSTRUCTIONS",
    "has_screen_recording_permission",
    "request_screen_recording_permission",
    "list_windows",
    "capture_window",
    "capture_rect",
    "copy_png_to_clipboard",
    "detect_scale",
]

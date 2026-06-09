"""macOS-native glue: Screen Recording permission detection, window
enumeration & per-window capture via Quartz, and image clipboard via
NSPasteboard.

Everything here is guarded so the module imports cleanly on non-mac platforms
(the functions then return safe fallbacks). The GUI uses feature-detection, not
import-time failure.
"""

from __future__ import annotations

import sys
from typing import List, Optional

import numpy as np

# Shared, OS-agnostic window descriptor (identical type across all backends).
from .base import WindowInfo  # noqa: F401  (re-exported for back-compat)

IS_MAC = sys.platform == "darwin"

# Lazy/optional imports — only meaningful on macOS with pyobjc installed.
try:  # pragma: no cover - platform dependent
    if IS_MAC:
        import Quartz  # type: ignore
        from Quartz import (  # type: ignore
            CGWindowListCopyWindowInfo,
            kCGWindowListOptionOnScreenOnly,
            kCGWindowListExcludeDesktopElements,
            kCGNullWindowID,
            CGWindowListCreateImage,
            CGRectNull,
            kCGWindowImageBoundsIgnoreFraming,
            kCGWindowListOptionIncludingWindow,
        )
        _HAVE_QUARTZ = True
    else:
        _HAVE_QUARTZ = False
except Exception:  # pragma: no cover
    _HAVE_QUARTZ = False

try:  # pragma: no cover - platform dependent
    if IS_MAC:
        from AppKit import (  # type: ignore
            NSPasteboard,
            NSPasteboardTypePNG,
            NSImage,
            NSBitmapImageRep,
        )
        from Foundation import NSData  # type: ignore
        _HAVE_APPKIT = True
    else:
        _HAVE_APPKIT = False
except Exception:  # pragma: no cover
    _HAVE_APPKIT = False


# --------------------------------------------------------------------------- #
# Screen Recording permission
# --------------------------------------------------------------------------- #

PERMISSION_INSTRUCTIONS = (
    "ScrollSnap needs macOS Screen Recording permission to capture the screen.\n\n"
    "Open  System Settings → Privacy & Security → Screen Recording,\n"
    "and enable the toggle for the app running ScrollSnap — that is your\n"
    "Terminal app (Terminal, iTerm, Warp) or the Python host. You may need to\n"
    "quit and relaunch that app (and ScrollSnap) for the change to take effect."
)


def has_screen_recording_permission() -> Optional[bool]:
    """Best-effort check of Screen Recording permission.

    Returns True / False, or None if it cannot be determined (non-mac, or the
    capability API is unavailable). On modern macOS the reliable signal is
    `CGPreflightScreenCaptureAccess`; we fall back to inspecting whether window
    titles are visible in the window list (they are hidden without permission).
    """
    if not IS_MAC or not _HAVE_QUARTZ:
        return None
    # Preferred API (macOS 10.15+).
    try:  # pragma: no cover - platform dependent
        if hasattr(Quartz, "CGPreflightScreenCaptureAccess"):
            return bool(Quartz.CGPreflightScreenCaptureAccess())
    except Exception:
        pass
    # Fallback heuristic: without permission, other apps' window names are blank.
    try:  # pragma: no cover
        wins = list_windows()
        named_other = [
            w for w in wins if w.title and w.owner not in ("", "ScrollSnap", "Python")
        ]
        return len(named_other) > 0
    except Exception:
        return None


def request_screen_recording_permission() -> None:
    """Trigger the system permission prompt (first request only)."""
    if IS_MAC and _HAVE_QUARTZ and hasattr(Quartz, "CGRequestScreenCaptureAccess"):
        try:  # pragma: no cover
            Quartz.CGRequestScreenCaptureAccess()
        except Exception:
            pass


# --------------------------------------------------------------------------- #
# Window enumeration & capture (Quartz)
# --------------------------------------------------------------------------- #

def list_windows() -> List[WindowInfo]:
    """On-screen windows, front-to-back, excluding desktop chrome."""
    if not IS_MAC or not _HAVE_QUARTZ:
        return []
    opts = kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements
    raw = CGWindowListCopyWindowInfo(opts, kCGNullWindowID) or []
    out: List[WindowInfo] = []
    for w in raw:
        bounds = w.get("kCGWindowBounds", {})
        layer = int(w.get("kCGWindowLayer", 0))
        # skip menu-bar / dock layer windows (layer != 0 usually = system chrome)
        width = int(bounds.get("Width", 0))
        height = int(bounds.get("Height", 0))
        if width < 40 or height < 40:
            continue
        out.append(
            WindowInfo(
                window_id=int(w.get("kCGWindowNumber", 0)),
                owner=str(w.get("kCGWindowOwnerName", "")),
                title=str(w.get("kCGWindowName", "") or ""),
                x=int(bounds.get("X", 0)),
                y=int(bounds.get("Y", 0)),
                width=width,
                height=height,
                layer=layer,
            )
        )
    # front-most (layer 0) first
    out.sort(key=lambda w: (w.layer, -w.width * w.height))
    return out


def capture_window(window_id: int) -> Optional[np.ndarray]:
    """Capture a single window by id -> RGBA ndarray (native/Retina pixels).

    Returns None if capture fails (e.g. DRM/secure window, or no permission).
    """
    if not IS_MAC or not _HAVE_QUARTZ:
        return None
    try:  # pragma: no cover - platform dependent
        image = CGWindowListCreateImage(
            CGRectNull,
            kCGWindowListOptionIncludingWindow,
            window_id,
            kCGWindowImageBoundsIgnoreFraming,
        )
        if image is None:
            return None
        return _cgimage_to_ndarray(image)
    except Exception:
        return None


def capture_rect(x: int, y: int, w: int, h: int) -> Optional[np.ndarray]:
    """Capture an arbitrary screen rectangle (logical coords) via Quartz.

    Used as a Quartz-based alternative to mss for per-region grabs; the GUI
    primarily uses mss but this is here for window-relative scroll capture.
    """
    if not IS_MAC or not _HAVE_QUARTZ:
        return None
    try:  # pragma: no cover
        rect = Quartz.CGRectMake(x, y, w, h)
        image = CGWindowListCreateImage(
            rect,
            kCGWindowListOptionOnScreenOnly,
            kCGNullWindowID,
            kCGWindowImageBoundsIgnoreFraming,
        )
        if image is None:
            return None
        return _cgimage_to_ndarray(image)
    except Exception:
        return None


def _cgimage_to_ndarray(image) -> Optional[np.ndarray]:  # pragma: no cover
    """Convert a CGImage to an (H, W, 4) uint8 RGBA ndarray."""
    width = Quartz.CGImageGetWidth(image)
    height = Quartz.CGImageGetHeight(image)
    if width == 0 or height == 0:
        return None
    cs = Quartz.CGColorSpaceCreateDeviceRGB()
    bytes_per_row = width * 4
    ctx = Quartz.CGBitmapContextCreate(
        None,
        width,
        height,
        8,
        bytes_per_row,
        cs,
        Quartz.kCGImageAlphaPremultipliedLast | Quartz.kCGBitmapByteOrder32Big,
    )
    Quartz.CGContextDrawImage(ctx, Quartz.CGRectMake(0, 0, width, height), image)
    data = Quartz.CGBitmapContextGetData(ctx)
    buf = (np.frombuffer(data, dtype=np.uint8, count=height * bytes_per_row)
           .reshape((height, width, 4))
           .copy())
    return buf


# --------------------------------------------------------------------------- #
# Image clipboard (NSPasteboard)
# --------------------------------------------------------------------------- #

def copy_png_to_clipboard(png_bytes: bytes) -> bool:
    """Place PNG bytes on the macOS clipboard as an image. Returns success."""
    if not IS_MAC or not _HAVE_APPKIT:
        return False
    try:  # pragma: no cover - platform dependent
        pb = NSPasteboard.generalPasteboard()
        pb.clearContents()
        data = NSData.dataWithBytes_length_(png_bytes, len(png_bytes))
        ok = pb.setData_forType_(data, NSPasteboardTypePNG)
        return bool(ok)
    except Exception:
        return False


# --------------------------------------------------------------------------- #
# Device-pixel scale (Retina)
# --------------------------------------------------------------------------- #

def detect_scale(monitor_index: int = 1) -> float:
    """Device-pixel scale of the main display (2.0 on Retina). 1.0 fallback.

    Quartz reports both the physical (pixel) and logical (point) width of the
    current display mode; their ratio is the backing-scale factor.
    """
    if not IS_MAC or not _HAVE_QUARTZ:
        return 1.0
    try:  # pragma: no cover - platform dependent
        main = Quartz.CGMainDisplayID()
        mode = Quartz.CGDisplayCopyDisplayMode(main)
        px_w = Quartz.CGDisplayModeGetPixelWidth(mode)
        pt_w = Quartz.CGDisplayModeGetWidth(mode)
        if pt_w:
            return float(px_w) / float(pt_w)
    except Exception:
        pass
    return 1.0

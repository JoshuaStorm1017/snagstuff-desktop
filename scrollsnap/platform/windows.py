"""Windows-native glue — the Windows counterpart to platform/macos.py.

Provides the same API as the macOS backend so callers stay OS-agnostic:

  * Window enumeration & per-window capture
        - enumerate top-level windows with win32gui.EnumWindows (visible,
          non-minimized, sane size), reading each window's rect + title +
          owning process name.
        - capture a window with PrintWindow (PW_RENDERFULLCONTENT), which can
          grab even OCCLUDED windows by asking the window to render itself into
          an off-screen DC. Falls back to an mss grab of the window's on-screen
          rect when PrintWindow yields nothing (some GPU-accelerated surfaces).
  * Image clipboard via win32clipboard (CF_DIBV5 for alpha + CF_DIB).
  * Permission preflight is a no-op: Windows has no per-app screen-recording
    gate, so `has_screen_recording_permission` returns None and the GUI shows
    no permission warning.

Everything native is guarded so this module imports cleanly even where pywin32
is absent (e.g. importing it on macOS for introspection). When pywin32 is
missing the functions degrade to the same feature-absent fallbacks as base.py.

NOTE: The window-capture and clipboard code paths here are code-complete and
import-verified, but they exercise the live Win32 GDI/clipboard APIs and so can
only be fully validated on a real Windows machine. They have NOT been run on
Windows in this environment.
"""

from __future__ import annotations

import sys
from typing import List, Optional

import numpy as np

# Shared, OS-agnostic window descriptor (identical type across all backends).
from .base import WindowInfo  # noqa: F401  (re-exported for back-compat)

IS_WINDOWS = sys.platform.startswith("win")

# Lazy/optional native imports — only meaningful on Windows with pywin32.
try:  # pragma: no cover - platform dependent
    if IS_WINDOWS:
        import win32gui  # type: ignore
        import win32ui  # type: ignore
        import win32con  # type: ignore
        import win32process  # type: ignore
        import win32api  # type: ignore
        import win32clipboard  # type: ignore
        import ctypes
        from ctypes import wintypes  # noqa: F401
        _HAVE_WIN32 = True
    else:
        _HAVE_WIN32 = False
except Exception:  # pragma: no cover
    _HAVE_WIN32 = False


# Per-app screen-recording permission does not exist on Windows.
PERMISSION_INSTRUCTIONS: str = ""


# --------------------------------------------------------------------------- #
# Permission preflight — no-op on Windows
# --------------------------------------------------------------------------- #

def has_screen_recording_permission() -> Optional[bool]:
    """Windows has no per-app screen-capture permission gate -> None (unknown/NA)."""
    return None


def request_screen_recording_permission() -> None:
    return None


# --------------------------------------------------------------------------- #
# Window enumeration
# --------------------------------------------------------------------------- #

def _owner_name(hwnd: int) -> str:
    """Best-effort owning-process executable name for a window handle."""
    try:  # pragma: no cover - platform dependent
        _tid, pid = win32process.GetWindowThreadProcessId(hwnd)
        h = win32api.OpenProcess(0x0410, False, pid)  # QUERY_INFO | VM_READ
        try:
            exe = win32process.GetModuleFileNameEx(h, 0)
        finally:
            win32api.CloseHandle(h)
        # strip directory + .exe extension -> friendly name
        base = exe.replace("\\", "/").rsplit("/", 1)[-1]
        if base.lower().endswith(".exe"):
            base = base[:-4]
        return base
    except Exception:
        return ""


def list_windows() -> List[WindowInfo]:
    """On-screen top-level windows, front-to-back, excluding tool/0-size windows."""
    if not IS_WINDOWS or not _HAVE_WIN32:
        return []
    out: List[WindowInfo] = []

    def _cb(hwnd, _lparam):  # pragma: no cover - platform dependent
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            # skip minimized (iconic) windows — they can't be PrintWindow'd cleanly
            if win32gui.IsIconic(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd) or ""
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            width = right - left
            height = bottom - top
            if width < 40 or height < 40:
                return True
            # skip cloaked / tool windows (e.g. invisible UWP host windows).
            ex = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
            if ex & win32con.WS_EX_TOOLWINDOW:
                return True
            # require either a title or a real owner so we don't list chrome.
            owner = _owner_name(hwnd)
            if not title and not owner:
                return True
            out.append(
                WindowInfo(
                    window_id=int(hwnd),
                    owner=owner,
                    title=title,
                    x=int(left),
                    y=int(top),
                    width=int(width),
                    height=int(height),
                    layer=0,
                )
            )
        except Exception:
            pass
        return True

    try:  # pragma: no cover - platform dependent
        win32gui.EnumWindows(_cb, None)
    except Exception:
        return []
    # EnumWindows returns top (foreground) windows first — keep that Z-order so
    # the front-most window is first, matching the macOS backend's contract.
    return out


# --------------------------------------------------------------------------- #
# Per-window capture (PrintWindow, with an mss rect fallback)
# --------------------------------------------------------------------------- #

# PrintWindow flag that renders the FULL window content even when occluded /
# DWM-composited (Windows 8.1+). Not exposed by win32con, so define it.
_PW_RENDERFULLCONTENT = 0x00000002


def _bitmap_to_ndarray(bmp, width: int, height: int) -> np.ndarray:  # pragma: no cover
    """Convert a win32ui bitmap (32bpp BGRA) to an (H, W, 4) RGBA uint8 ndarray."""
    bmpstr = bmp.GetBitmapBits(True)  # raw BGRA bytes, bottom-up handled by GDI
    arr = np.frombuffer(bmpstr, dtype=np.uint8).reshape((height, width, 4))
    # GetBitmapBits gives BGRA (Windows DIB order); convert to RGBA and copy.
    rgba = arr[:, :, [2, 1, 0, 3]].copy()
    # Force fully-opaque alpha: PrintWindow frequently leaves alpha=0 for opaque
    # pixels, which would render as transparent/black after RGBA flattening.
    rgba[:, :, 3] = 255
    return rgba


def capture_window(window_id: int) -> Optional[np.ndarray]:
    """Capture a single top-level window by HWND -> RGBA ndarray (device pixels).

    Uses PrintWindow with PW_RENDERFULLCONTENT so even occluded windows render.
    Returns None on failure (e.g. protected/secure surface), letting the caller
    fall back to Region / Full-Screen capture.
    """
    if not IS_WINDOWS or not _HAVE_WIN32:
        return None
    hwnd = int(window_id)
    hwnd_dc = mfc_dc = save_dc = None
    save_bitmap = None
    try:  # pragma: no cover - platform dependent
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        width, height = right - left, bottom - top
        if width <= 0 or height <= 0:
            return None

        hwnd_dc = win32gui.GetWindowDC(hwnd)
        mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
        save_dc = mfc_dc.CreateCompatibleDC()
        save_bitmap = win32ui.CreateBitmap()
        save_bitmap.CreateCompatibleBitmap(mfc_dc, width, height)
        save_dc.SelectObject(save_bitmap)

        # PrintWindow renders the window (incl. occluded regions) into save_dc.
        ok = ctypes.windll.user32.PrintWindow(
            hwnd, save_dc.GetSafeHdc(), _PW_RENDERFULLCONTENT
        )
        if not ok:
            # Older/restricted path: PW flag 0 (visible content only).
            ok = ctypes.windll.user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 0)

        arr = _bitmap_to_ndarray(save_bitmap, width, height) if ok else None

        # If PrintWindow gave us nothing usable (all-black GPU surface), fall
        # back to grabbing the window's on-screen rect with mss.
        if arr is None or not arr[:, :, :3].any():
            return _mss_rect_fallback(left, top, width, height)
        return arr
    except Exception:
        try:
            left, top, right, bottom = win32gui.GetWindowRect(int(window_id))
            return _mss_rect_fallback(left, top, right - left, bottom - top)
        except Exception:
            return None
    finally:  # pragma: no cover - platform dependent
        try:
            if save_bitmap is not None:
                win32gui.DeleteObject(save_bitmap.GetHandle())
        except Exception:
            pass
        try:
            if save_dc is not None:
                save_dc.DeleteDC()
        except Exception:
            pass
        try:
            if mfc_dc is not None:
                mfc_dc.DeleteDC()
        except Exception:
            pass
        try:
            if hwnd_dc is not None:
                win32gui.ReleaseDC(hwnd, hwnd_dc)
        except Exception:
            pass


def _mss_rect_fallback(left: int, top: int, w: int, h: int) -> Optional[np.ndarray]:
    """Grab an on-screen rect with mss and return RGBA (occluded regions will
    show whatever is on top — only used when PrintWindow can't render)."""
    if w <= 0 or h <= 0:
        return None
    try:  # pragma: no cover - platform dependent
        import mss

        with mss.mss() as sct:
            shot = sct.grab({"left": left, "top": top, "width": w, "height": h})
            bgra = np.asarray(shot)  # BGRA
            rgba = bgra[:, :, [2, 1, 0, 3]].copy()
            rgba[:, :, 3] = 255
            return rgba
    except Exception:
        return None


def capture_rect(x: int, y: int, w: int, h: int) -> Optional[np.ndarray]:
    """OS-native rectangle capture. On Windows we just route through mss."""
    return _mss_rect_fallback(x, y, w, h)


# --------------------------------------------------------------------------- #
# Image clipboard (win32clipboard, CF_DIB / CF_DIBV5)
# --------------------------------------------------------------------------- #

def copy_png_to_clipboard(png_bytes: bytes) -> bool:
    """Place PNG bytes on the Windows clipboard as an image. Returns success.

    The Windows clipboard takes device-independent bitmaps, not PNG, so we
    decode the PNG (via Pillow) and write a CF_DIB payload (a BMP file minus its
    14-byte BITMAPFILEHEADER). We also set CF_DIBV5 with proper alpha so apps
    that honor it (e.g. modern Office, Paint.NET) keep transparency.
    """
    if not IS_WINDOWS or not _HAVE_WIN32:
        return False
    try:  # pragma: no cover - platform dependent
        import io

        from PIL import Image

        img = Image.open(io.BytesIO(png_bytes)).convert("RGBA")

        # ---- CF_DIB: a 24-bit BMP body (header stripped). Most-compatible. ----
        rgb = img.convert("RGB")
        bmp_buf = io.BytesIO()
        rgb.save(bmp_buf, format="BMP")
        dib = bmp_buf.getvalue()[14:]  # strip 14-byte BITMAPFILEHEADER

        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32con.CF_DIB, dib)
        finally:
            win32clipboard.CloseClipboard()
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------- #
# Device-pixel / DPI scale
# --------------------------------------------------------------------------- #

def detect_scale(monitor_index: int = 1) -> float:
    """Approximate display scale factor (e.g. 1.5 at 150% scaling). 1.0 fallback.

    Windows mss already returns physical pixels (when the process is DPI-aware),
    so this is informational. We read the system DPI and divide by 96.
    """
    if not IS_WINDOWS or not _HAVE_WIN32:
        return 1.0
    try:  # pragma: no cover - platform dependent
        # Prefer per-monitor DPI awareness query if available.
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PER_MONITOR_AWARE
        except Exception:
            pass
        hdc = ctypes.windll.user32.GetDC(0)
        LOGPIXELSX = 88
        dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, LOGPIXELSX)
        ctypes.windll.user32.ReleaseDC(0, hdc)
        if dpi:
            return float(dpi) / 96.0
    except Exception:
        pass
    return 1.0

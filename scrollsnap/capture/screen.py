"""Full-screen / region frame grabs via mss, plus monitor enumeration.

mss is fast and cross-platform; on macOS it still requires Screen Recording
permission (the same as Quartz). We normalise everything to RGB ndarrays.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

import numpy as np

from ..imageutil import bgra_to_rgb


@dataclass
class Monitor:
    index: int          # 0 = "all monitors" virtual; 1..N = real displays
    left: int
    top: int
    width: int
    height: int

    @property
    def label(self) -> str:
        if self.index == 0:
            return f"All displays  [{self.width}×{self.height}]"
        return f"Display {self.index}  [{self.width}×{self.height}] @({self.left},{self.top})"


def _mss():
    import mss  # local import so the module imports without mss present at lint
    return mss.mss()


def list_monitors() -> List[Monitor]:
    try:
        with _mss() as sct:
            mons = sct.monitors  # [0] = virtual all, [1..] = each display
            out = []
            for i, m in enumerate(mons):
                out.append(
                    Monitor(i, m["left"], m["top"], m["width"], m["height"])
                )
            return out
    except Exception:
        return []


def grab_rect(left: int, top: int, width: int, height: int) -> Optional[np.ndarray]:
    """Grab an arbitrary screen rectangle -> RGB ndarray (native pixels)."""
    if width <= 0 or height <= 0:
        return None
    try:
        with _mss() as sct:
            shot = sct.grab(
                {"left": left, "top": top, "width": width, "height": height}
            )
            arr = np.asarray(shot)  # BGRA
            return np.ascontiguousarray(bgra_to_rgb(arr))
    except Exception:
        return None


def grab_monitor(monitor_index: int) -> Optional[np.ndarray]:
    """Grab an entire display (monitor_index per list_monitors)."""
    try:
        with _mss() as sct:
            mons = sct.monitors
            if monitor_index < 0 or monitor_index >= len(mons):
                return None
            shot = sct.grab(mons[monitor_index])
            arr = np.asarray(shot)
            return np.ascontiguousarray(bgra_to_rgb(arr))
    except Exception:
        return None


def detect_scale(monitor_index: int = 1) -> float:
    """Device-pixel scale of a display (2.0 on Retina). Best-effort.

    mss reports physical pixels; comparing to the logical size from Quartz (if
    available) yields the scale. Falls back to 1.0.
    """
    try:
        from ..platform.macos import IS_MAC
        if not IS_MAC:
            return 1.0
        import Quartz  # type: ignore
        main = Quartz.CGMainDisplayID()
        mode = Quartz.CGDisplayCopyDisplayMode(main)
        px_w = Quartz.CGDisplayModeGetPixelWidth(mode)
        pt_w = Quartz.CGDisplayModeGetWidth(mode)
        if pt_w:
            return float(px_w) / float(pt_w)
    except Exception:
        pass
    return 1.0

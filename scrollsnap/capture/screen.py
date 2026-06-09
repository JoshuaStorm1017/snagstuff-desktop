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
    """Device-pixel scale of a display (2.0 on mac Retina, 1.5 at Windows 150%).

    Best-effort and cross-platform: delegates to the active platform backend
    (Quartz on macOS, DPI on Windows). Falls back to 1.0 when unknown.
    """
    try:
        from .. import platform as platform_glue
        return platform_glue.detect_scale(monitor_index)
    except Exception:
        return 1.0

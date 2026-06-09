"""Fallback platform backend + the shared WindowInfo type.

This module owns the OS-agnostic `WindowInfo` dataclass (re-used by every
backend so the type is identical everywhere) and provides a graceful no-op
implementation of the platform API for systems without a dedicated backend
(e.g. Linux). The package still imports and the app still runs — window
enumeration / per-window capture / image clipboard simply report "unsupported"
and the GUI falls back to Region / Full-Screen capture and Save-to-file.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

import numpy as np


@dataclass
class WindowInfo:
    window_id: int
    owner: str
    title: str
    x: int
    y: int
    width: int
    height: int
    layer: int

    @property
    def label(self) -> str:
        t = self.title.strip() or "(untitled)"
        return f"{self.owner} — {t}  [{self.width}×{self.height}]"


# No per-app screen-recording gate on the generic fallback.
PERMISSION_INSTRUCTIONS: str = ""


def has_screen_recording_permission() -> Optional[bool]:
    return None


def request_screen_recording_permission() -> None:
    return None


def list_windows() -> List[WindowInfo]:
    return []


def capture_window(window_id: int) -> Optional[np.ndarray]:
    return None


def capture_rect(x: int, y: int, w: int, h: int) -> Optional[np.ndarray]:
    return None


def copy_png_to_clipboard(png_bytes: bytes) -> bool:
    return False


def detect_scale(monitor_index: int = 1) -> float:
    return 1.0

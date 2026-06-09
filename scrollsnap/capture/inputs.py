"""Synthetic scroll input + a default mss-backed region grabber.

These are the concrete backends injected into the scrolling-capture engine.
Kept separate so the engine stays pure/testable.
"""

from __future__ import annotations

from typing import Optional

import numpy as np

from .screen import grab_rect
from .scrolling import Region


def default_grab(region: Region) -> Optional[np.ndarray]:
    """Grab the capture region as an RGB ndarray via mss (native pixels)."""
    return grab_rect(region.left, region.top, region.width, region.height)


def default_scroll(x: int, y: int, clicks: int) -> None:
    """Move to (x, y) and send `clicks` downward wheel steps via pyautogui.

    Cross-platform: on both macOS and Windows pyautogui.scroll(negative) scrolls
    the content DOWNWARD (reveals lower rows) — the capture direction — so we
    send NEGATIVE units on every OS. We move the cursor first because many apps
    only scroll the pane under the pointer.

    (Wheel-unit magnitude differs per OS — macOS treats units as "lines",
    Windows as wheel notches — but the stitcher measures the real per-frame
    offset by correlation regardless, so an exact unit count isn't required.)
    """
    import pyautogui

    pyautogui.FAILSAFE = False
    try:
        pyautogui.moveTo(x, y)
        # negative => scroll content downward (reveal lower rows) on mac & Windows
        pyautogui.scroll(-abs(clicks))
    except Exception:
        pass

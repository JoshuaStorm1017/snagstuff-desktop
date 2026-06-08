"""Scrolling-capture orchestration.

Two modes, both feeding the SAME proven stitch engine (scrollsnap.stitch):

  * AUTO   — we own the scroll: move the mouse over the scroll point, send small
             wheel steps via pyautogui, grab a fixed region after each step, and
             stop when the stitcher reports bottom (offset -> 0) or limits hit.
  * MANUAL — the USER scrolls at their own pace; we grab the fixed region on a
             timer until they press the stop hotkey. Robust fallback for apps
             where synthetic wheel events don't scroll (some native lists, VMs).

This module is GUI-agnostic: it takes a `grab(region)->ndarray` callable and a
`scroll(x,y,clicks)` callable injected by the caller, so it stays testable and
the real backends (mss + pyautogui) are wired in by the UI. Progress is reported
through a callback: `on_progress(frame_index, stitched_height)`.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np

from ..stitch.stitcher import ScrollStitcher, StitchConfig, StitchResult


@dataclass
class Region:
    left: int
    top: int
    width: int
    height: int


GrabFn = Callable[[Region], Optional[np.ndarray]]
ScrollFn = Callable[[int, int, int], None]  # (x, y, clicks)
ProgressFn = Callable[[int, int], None]     # (frame_index, stitched_height)
StopCheckFn = Callable[[], bool]            # returns True to stop (manual mode)


@dataclass
class ScrollCaptureSettings:
    scroll_step_clicks: int = 3      # wheel clicks per auto step
    frame_delay: float = 0.35        # seconds to let content settle/animate
    max_frames: int = 400
    settle_first: float = 0.25       # initial pause before first auto step
    stitch: StitchConfig = None      # type: ignore

    def stitch_cfg(self) -> StitchConfig:
        return self.stitch or StitchConfig()


def auto_scroll_capture(
    region: Region,
    scroll_point: tuple[int, int],
    grab: GrabFn,
    scroll: ScrollFn,
    settings: Optional[ScrollCaptureSettings] = None,
    on_progress: Optional[ProgressFn] = None,
    should_cancel: Optional[StopCheckFn] = None,
) -> StitchResult:
    """Drive an auto-scroll capture and return the stitched result.

    `scroll_point` is where the wheel events are delivered (usually inside the
    scrollable pane). Negative clicks scroll DOWN on macOS natural scrolling; we
    abstract that with positive `scroll_step_clicks` meaning "scroll content
    downward / reveal lower content" and let the injected `scroll` handle sign.
    """
    s = settings or ScrollCaptureSettings()
    stitcher = ScrollStitcher(s.stitch_cfg())

    sx, sy = scroll_point
    time.sleep(s.settle_first)

    first = grab(region)
    if first is None:
        return stitcher.result()
    stitcher.add_frame(first)
    if on_progress:
        on_progress(1, stitcher.result().image.shape[0])

    for i in range(2, s.max_frames + 1):
        if should_cancel and should_cancel():
            break
        scroll(sx, sy, s.scroll_step_clicks)
        time.sleep(s.frame_delay)
        frame = grab(region)
        if frame is None:
            break
        stitcher.add_frame(frame)
        if on_progress:
            on_progress(i, stitcher._written_rows)
        if stitcher.reached_bottom or stitcher.hit_height_cap:
            break

    return stitcher.result()


def manual_panoramic_capture(
    region: Region,
    grab: GrabFn,
    settings: Optional[ScrollCaptureSettings] = None,
    on_progress: Optional[ProgressFn] = None,
    should_stop: Optional[StopCheckFn] = None,
    poll_interval: float = 0.12,
) -> StitchResult:
    """Capture continuously while the USER scrolls; stop on `should_stop()`.

    We grab on a fixed poll interval and feed every frame to the stitcher. The
    stitcher naturally ignores duplicate frames (offset ~0) so polling faster
    than the user scrolls is harmless — it just won't append until new content
    appears. Stops when the user signals stop, or bottom/limits are reached.
    """
    s = settings or ScrollCaptureSettings()
    stitcher = ScrollStitcher(s.stitch_cfg())

    first = grab(region)
    if first is None:
        return stitcher.result()
    stitcher.add_frame(first)
    frames = 1
    if on_progress:
        on_progress(frames, stitcher._written_rows)

    # Manual mode should not auto-stop on a momentary pause, so we DON'T break on
    # reached_bottom here (the user may pause then resume). We rely on the stop
    # signal. We do honour the hard frame/height caps.
    idle_polls = 0
    # ~8s of no movement => assume done (guard against a zero poll interval).
    max_idle_polls = int(8.0 / poll_interval) if poll_interval > 0 else 400
    while True:
        if should_stop and should_stop():
            break
        if stitcher.hit_height_cap:
            break
        if frames >= s.max_frames * 4:  # generous cap for manual polling
            break
        time.sleep(poll_interval)
        frame = grab(region)
        if frame is None:
            break
        prev_rows = stitcher._written_rows
        stitcher.add_frame(frame)
        frames += 1
        if stitcher._written_rows > prev_rows:
            idle_polls = 0
            if on_progress:
                on_progress(frames, stitcher._written_rows)
        else:
            idle_polls += 1
            if idle_polls >= max_idle_polls:
                # long idle — assume the user is done even without explicit stop
                break

    return stitcher.result()

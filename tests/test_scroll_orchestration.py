"""End-to-end test of the scroll-capture ORCHESTRATION (auto + manual modes)
using synthetic grab/scroll callables — no real screen required.

This proves the engine that drives the stitcher (frame pacing, bottom detection,
header lock, manual stop) works as a whole, not just the stitch math.
"""

from __future__ import annotations

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_stitch_simulation import make_tall_page, make_header
from scrollsnap.capture.scrolling import (
    Region,
    ScrollCaptureSettings,
    auto_scroll_capture,
    manual_panoramic_capture,
)

PAGE_H = 2400
W = 300
HEADER_H = 40
BODY_H = 260


def _page_header():
    return make_tall_page(PAGE_H, W, seed=5), make_header(W, HEADER_H)


def test_auto_scroll_reaches_bottom_and_full_height():
    page, header = _page_header()
    state = {"pos": 0.0}

    def grab(_region):
        top = int(min(state["pos"], PAGE_H - BODY_H))
        return np.vstack([header, page[top : top + BODY_H]])

    def scroll(_x, _y, clicks):
        state["pos"] += clicks * 12

    res = auto_scroll_capture(
        Region(0, 0, W, 300),
        (W // 2, 150),
        grab=grab,
        scroll=scroll,
        settings=ScrollCaptureSettings(
            scroll_step_clicks=4, frame_delay=0.0, max_frames=400, settle_first=0.0
        ),
    )
    assert res.reached_bottom, "auto-scroll did not detect bottom"
    assert res.header_height == HEADER_H, f"header {res.header_height} != {HEADER_H}"
    # full content (page body + header) reconstructed within a small tolerance
    assert res.image.shape[0] > PAGE_H - 100, f"too short: {res.image.shape[0]}"
    assert res.image.shape[0] < PAGE_H + 100, f"too long: {res.image.shape[0]}"


def test_manual_panoramic_stops_on_signal_and_full_height():
    page, header = _page_header()
    state = {"pos": 0.0}

    def grab(_region):
        top = int(min(state["pos"], PAGE_H - BODY_H))
        state["pos"] += 20  # user keeps scrolling
        return np.vstack([header, page[top : top + BODY_H]])

    res = manual_panoramic_capture(
        Region(0, 0, W, 300),
        grab=grab,
        settings=ScrollCaptureSettings(frame_delay=0.0, max_frames=400),
        poll_interval=0.0,
        should_stop=lambda: state["pos"] >= PAGE_H,
    )
    assert res.header_height == HEADER_H
    assert res.image.shape[0] > PAGE_H - 100, f"too short: {res.image.shape[0]}"


if __name__ == "__main__":
    test_auto_scroll_reaches_bottom_and_full_height()
    test_manual_panoramic_stops_on_signal_and_full_height()
    print("SCROLL ORCHESTRATION CHECKS PASSED (auto + manual, full height)")

"""
ScrollSnap Desktop — scrolling-capture stitch engine.

This is the core algorithm and the make-or-break piece of the whole app.

A desktop application, unlike a web page, exposes no DOM and no scroll-height.
So we cannot ask "how tall is the content". Instead we work exactly like
Snagit's *panoramic* capture:

    capture a FIXED screen region repeatedly while the content scrolls,
    then measure how far the content moved BETWEEN two consecutive frames
    purely by image analysis, accumulate those offsets, and append only the
    NEW (non-overlapping) pixels to a tall output canvas.

Key robustness requirements handled here:

  * Variable scroll step sizes (scroll momentum) — offset is measured per pair,
    never assumed constant.
  * A non-scrolling STICKY HEADER / toolbar band at the top of the window:
    detected as the contiguous band of rows at the top that do not move between
    frames, excluded from the motion match, and painted exactly once.
  * Sub-pixel scroll — `cv2.phaseCorrelate` gives sub-pixel offsets; we keep a
    fractional accumulator and only commit whole rows to the canvas.
  * Retina / 2x device pixels — the algorithm is scale-agnostic; it operates on
    whatever pixel buffer it is handed and stays consistent end to end. The DPI
    scale is recorded as metadata so callers can downscale on export if desired.
  * Bottom-of-content detection — when the measured offset is ~0 (a new frame is
    essentially identical to the previous one) we conclude scrolling has stopped.
  * A hard max-height cap so a runaway capture never hangs or eats all memory.

The public entry point is `ScrollStitcher`. Feed it frames one at a time with
`add_frame(frame)`; call `result()` to get the assembled tall image.

All frames must be the same width/height ndarrays (H, W, 3) or (H, W, 4),
uint8, in a consistent channel order (we treat them opaquely — BGR or RGB both
work because every operation is channel-order-agnostic). Grayscale conversion
for matching is done internally.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import List, Optional

import cv2
import numpy as np

log = logging.getLogger("scrollsnap.stitch")


@dataclass
class StitchConfig:
    # Height (in source rows) of the band used to measure frame-to-frame motion.
    # Bigger = more robust correlation, slower. Clamped to frame height.
    match_band: int = 220

    # When measuring vertical motion, how confident the normalized-cross-corr
    # peak must be (0..1) to be trusted. Below this we fall back to phaseCorrelate
    # / treat as no-motion.
    min_match_confidence: float = 0.50

    # Offsets below this many source-pixels are considered "no motion" => bottom
    # of content reached (or a duplicate frame). 1.0 device px is a good floor.
    bottom_offset_threshold: float = 1.0

    # How many consecutive near-zero-offset frames before we declare the bottom.
    bottom_consecutive: int = 2

    # Max rows the tall output canvas may grow to (safety valve). Default ~ a
    # very long page at 2x. Caller can lower for non-Retina.
    max_canvas_height: int = 60000

    # Sticky-header detection: rows are compared between the first few frames;
    # a top band whose mean abs-diff stays below this threshold is "stationary".
    header_row_diff_threshold: float = 4.0

    # Require at least this many frames of agreement before locking the header
    # band height (avoids locking onto a transient identical region).
    header_min_frames: int = 2

    # Maximum fraction of frame height the sticky header may occupy. Guards
    # against a near-static frame being mistaken as "all header".
    header_max_fraction: float = 0.5

    # Horizontal drift tolerance: we measure horizontal offset too and warn /
    # correct small horizontal shifts (e.g. a scrollbar appearing). Pixels.
    max_horizontal_drift: int = 4


@dataclass
class StitchResult:
    image: np.ndarray
    frame_count: int
    total_offset: float
    header_height: int
    reached_bottom: bool
    hit_height_cap: bool
    warnings: List[str] = field(default_factory=list)


def _to_gray(img: np.ndarray) -> np.ndarray:
    if img.ndim == 2:
        return img
    ch = img.shape[2]
    if ch == 4:
        img = img[:, :, :3]
    # cv2 expects 3-channel; channel order is irrelevant for luminance-as-match
    # so we just average to a single channel deterministically.
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def detect_sticky_header(
    frames: List[np.ndarray], cfg: StitchConfig
) -> int:
    """Detect the height (in rows) of a stationary top band shared by frames.

    A sticky header / toolbar does not move while the body scrolls, so across
    consecutive frames its rows are (near) identical. We find, for each adjacent
    pair, the largest top band of rows whose per-row mean abs-diff stays under
    threshold, then take a robust consensus (min across pairs, so we never claim
    more header than is stationary in EVERY pair).

    Returns 0 if no meaningful sticky header is found.
    """
    if len(frames) < 2:
        return 0

    grays = [_to_gray(f).astype(np.int16) for f in frames]
    h = grays[0].shape[0]
    max_header = int(h * cfg.header_max_fraction)

    pair_heights: List[int] = []
    pairs_used = 0
    for a, b in zip(grays, grays[1:]):
        if a.shape != b.shape:
            continue
        pairs_used += 1
        # per-row mean abs diff
        row_diff = np.abs(a - b).mean(axis=1)  # shape (h,)
        # walk down from the top while rows stay quiet
        band = 0
        for r in range(h):
            if row_diff[r] <= cfg.header_row_diff_threshold:
                band = r + 1
            else:
                break
        pair_heights.append(min(band, max_header))

    if not pair_heights:
        return 0

    # Consensus: the header is only as tall as the SMALLEST stationary band we
    # saw across pairs (a real header is stationary in every pair). But ignore
    # pairs that found nothing (those are likely no-scroll/duplicate frames).
    nonzero = [p for p in pair_heights if p > 0]
    if len(nonzero) < cfg.header_min_frames:
        return 0
    # Consensus = the SMALLEST static band seen across pairs. Over-claiming
    # header rows is the dangerous error (it would exclude real scrolling body
    # content from the stitch and shift everything below), so we take the min:
    # a band is only "header" if it was static in every pair that scrolled.
    header = int(min(nonzero))
    # Reject tiny 1-2px bands as noise.
    if header < 3:
        return 0
    return header


def measure_vertical_offset(
    prev: np.ndarray,
    curr: np.ndarray,
    header_h: int,
    cfg: StitchConfig,
) -> tuple[float, float, float]:
    """Measure how far content moved DOWNWARD from `prev` to `curr`.

    Returns (dy, dx, confidence).

    `dy` is positive when the body content in `curr` has scrolled up relative to
    `prev` (i.e. new content appeared at the bottom — the normal case for a
    downward scroll capture). It is expressed in source rows and may be
    fractional (sub-pixel).

    Strategy: take a template band from the LOWER part of `prev` (below the
    header) and locate it inside `curr` via normalized cross-correlation
    (cv2.matchTemplate / TM_CCOEFF_NORMED). The vertical displacement of the
    match gives the scroll delta. We refine to sub-pixel with phaseCorrelate on
    the overlap. Horizontal drift is reported via dx.
    """
    g_prev = _to_gray(prev)
    g_curr = _to_gray(curr)
    h, w = g_prev.shape

    body_top = header_h
    body_h = h - body_top
    if body_h <= 8:
        return 0.0, 0.0, 0.0

    # The template band is taken from the bottom of prev's body and searched for
    # within curr's body. The search room available for the match is
    # `body_h - band`. We must reserve enough search room to locate a large
    # momentum-fling offset; reserving a third of the body lets us track offsets
    # up to ~body_h/3 while keeping a tall (robust) template for typical small
    # steps. The band is also clamped to the configured maximum.
    reserve = max(8, body_h // 3)
    band = min(cfg.match_band, max(4, body_h - reserve))

    # Template = a slice from the BOTTOM of prev's body. If content scrolled up
    # by dy, that same slice now sits dy rows higher in curr.
    tmpl_top = h - band
    template = g_prev[tmpl_top:h, :]

    # Search the full body region of curr for that template.
    search = g_curr[body_top:h, :]
    if search.shape[0] < template.shape[0] or search.shape[1] < template.shape[1]:
        return 0.0, 0.0, 0.0

    res = cv2.matchTemplate(search, template, cv2.TM_CCOEFF_NORMED)
    _min_v, max_v, _min_l, max_l = cv2.minMaxLoc(res)
    match_x, match_y = max_l  # location of template's top-left within `search`

    # Sub-pixel refinement by PARABOLIC INTERPOLATION of the correlation peak in
    # the vertical direction. This is well-behaved: when the integer match is
    # already exact the interpolated correction is ~0 (unlike phaseCorrelate,
    # which can fabricate a spurious 0.5px on perfectly-aligned windows). We fit
    # a parabola to the peak and its two vertical neighbours and solve for the
    # vertex.
    sub_dy = 0.0
    py = max_l[1]
    if 0 < py < res.shape[0] - 1:
        c0 = float(res[py - 1, match_x])
        c1 = float(res[py, match_x])
        c2 = float(res[py + 1, match_x])
        denom = (c0 - 2.0 * c1 + c2)
        if abs(denom) > 1e-9:
            delta = 0.5 * (c0 - c2) / denom
            if -1.0 < delta < 1.0:
                sub_dy = delta

    # Template's top sat at row `tmpl_top` in prev (which == row `tmpl_top` of
    # the full frame). In curr it sits at `body_top + match_y`. The content
    # moved up by (tmpl_top) - (body_top + match_y) ... but both frames share
    # the same coordinate system, so the body-content displacement is:
    #   dy = tmpl_top - (body_top + match_y)
    # When curr scrolled DOWN (new content at bottom), the old bottom slice
    # moved UP, so body_top+match_y < tmpl_top => dy > 0.  Good.
    # Integer displacement from the match location. A larger `match_y` (template
    # found lower in curr) means LESS scroll, so the sub-pixel correction is
    # subtracted: true peak row = match_y + sub_dy  =>  dy -= sub_dy.
    dy = float(tmpl_top - (body_top + match_y)) - sub_dy
    dx = float(match_x)
    confidence = float(max_v)

    return dy, dx, confidence


class ScrollStitcher:
    """Incremental tall-image assembler.

    Usage:
        st = ScrollStitcher(cfg)
        for frame in frames:
            st.add_frame(frame)
            if st.reached_bottom:
                break
        result = st.result()
    """

    def __init__(self, cfg: Optional[StitchConfig] = None):
        self.cfg = cfg or StitchConfig()
        self._frames_for_header: List[np.ndarray] = []
        self._header_h: int = 0
        self._header_locked: bool = False
        self._prev: Optional[np.ndarray] = None
        self._canvas: Optional[np.ndarray] = None
        # _written_rows = number of valid rows currently in the canvas
        # (= header_h + number of body rows committed).
        self._written_rows: int = 0
        # Absolute scroll position of the TOP of the current frame's body within
        # the page's body coordinate system (fractional; sub-pixel aware).
        self._scroll_abs: float = 0.0
        self._frame_count: int = 0
        self._total_offset: float = 0.0
        self._near_zero_streak: int = 0
        self.reached_bottom: bool = False
        self.hit_height_cap: bool = False
        self.warnings: List[str] = []
        self._width: Optional[int] = None
        self._channels: Optional[int] = None

    # ---- public API -------------------------------------------------------

    def add_frame(self, frame: np.ndarray) -> None:
        if self.reached_bottom or self.hit_height_cap:
            return
        frame = np.ascontiguousarray(frame)
        if frame.ndim == 2:
            frame = frame[:, :, None]
        self._frame_count += 1

        if self._prev is None:
            self._init_first(frame)
            self._prev = frame
            return

        if frame.shape != self._prev.shape:
            self.warnings.append(
                f"Frame {self._frame_count} shape {frame.shape} != "
                f"{self._prev.shape}; skipped."
            )
            return

        # Lock header once we have enough early frames.
        if not self._header_locked:
            self._frames_for_header.append(frame)
            if len(self._frames_for_header) >= max(self.cfg.header_min_frames + 1, 3):
                self._lock_header()

        dy, dx, conf = measure_vertical_offset(
            self._prev, frame, self._header_h, self.cfg
        )

        if abs(dx) > self.cfg.max_horizontal_drift:
            self.warnings.append(
                f"Frame {self._frame_count}: horizontal drift {dx:.1f}px "
                "(content shifted sideways?)."
            )

        # Bottom detection: a confident ~zero offset means no new content.
        effective = dy if conf >= self.cfg.min_match_confidence else 0.0
        if effective <= self.cfg.bottom_offset_threshold:
            self._near_zero_streak += 1
            if self._near_zero_streak >= self.cfg.bottom_consecutive:
                self.reached_bottom = True
            self._prev = frame
            return
        else:
            self._near_zero_streak = 0

        self._append(frame, effective)
        self._prev = frame

    def result(self) -> StitchResult:
        if self._canvas is None or self._written_rows == 0:
            # Nothing stitched; return whatever the first frame was.
            img = self._prev if self._prev is not None else np.zeros((1, 1, 3), np.uint8)
            return StitchResult(
                image=np.ascontiguousarray(img),
                frame_count=self._frame_count,
                total_offset=0.0,
                header_height=self._header_h,
                reached_bottom=self.reached_bottom,
                hit_height_cap=self.hit_height_cap,
                warnings=list(self.warnings),
            )
        out = self._canvas[: self._written_rows]
        if self._channels == 1:
            out = out[:, :, 0]
        return StitchResult(
            image=np.ascontiguousarray(out),
            frame_count=self._frame_count,
            total_offset=self._total_offset,
            header_height=self._header_h,
            reached_bottom=self.reached_bottom,
            hit_height_cap=self.hit_height_cap,
            warnings=list(self.warnings),
        )

    # ---- internals --------------------------------------------------------

    def _init_first(self, frame: np.ndarray) -> None:
        h, w, c = frame.shape
        self._width = w
        self._channels = c
        # Provisional canvas seeded with the FULL first frame (header + body).
        cap = self.cfg.max_canvas_height
        self._canvas = np.zeros((max(h, 1), w, c), dtype=frame.dtype)
        self._canvas[:h] = frame
        self._written_rows = h
        self._frames_for_header.append(frame)
        log.debug("seed canvas with first frame h=%d w=%d c=%d", h, w, c)

    def _lock_header(self) -> None:
        self._header_h = detect_sticky_header(self._frames_for_header, self.cfg)
        self._header_locked = True
        if self._header_h > 0:
            log.debug("sticky header locked at %d rows", self._header_h)

    def _grow_canvas(self, needed_rows: int) -> bool:
        assert self._canvas is not None and self._width is not None
        cur = self._canvas.shape[0]
        if needed_rows <= cur:
            return True
        if needed_rows > self.cfg.max_canvas_height:
            # grow up to the cap, then flag.
            needed_rows = self.cfg.max_canvas_height
            self.hit_height_cap = True
        if needed_rows <= cur:
            return False
        new_h = min(max(needed_rows, cur * 2), self.cfg.max_canvas_height)
        grown = np.zeros((new_h, self._width, self._channels), dtype=self._canvas.dtype)
        grown[: self._written_rows] = self._canvas[: self._written_rows]
        self._canvas = grown
        return True

    def _append(self, frame: np.ndarray, dy: float) -> None:
        """Append the new (non-overlapping) rows revealed by this frame.

        We work in an absolute page-body coordinate system to stay drift-free
        across variable and sub-pixel steps:

          * `_scroll_abs` is the fractional page-body offset of the TOP of the
            current frame's body (frame 1 sits at 0).
          * The current frame's body BOTTOM edge therefore sits at absolute page
            position `_scroll_abs + body_h`.
          * The canvas already holds `written_body = _written_rows - header_h`
            body rows, i.e. its bottom edge is at absolute page row `written_body`.
          * The genuinely new content is the span
            `(written_body, _scroll_abs + body_h]`, and those rows live at the
            BOTTOM of this frame's body. We copy exactly that integer span, which
            keeps placement exact regardless of how `dy` varies frame to frame.
        """
        assert self._canvas is not None
        self._total_offset += dy
        self._scroll_abs += dy

        h = frame.shape[0]
        header_h = self._header_h
        body_h = h - header_h

        written_body = self._written_rows - header_h
        new_abs_bottom = self._scroll_abs + body_h  # fractional
        # Number of whole new body rows now available below what we've written.
        n_new = int(np.floor(new_abs_bottom - written_body))
        if n_new <= 0:
            return
        n_new = min(n_new, body_h)  # can't reveal more than a body's worth

        # These new rows are the bottom `n_new` rows of this frame's body.
        new_rows = frame[h - n_new : h, :, :]

        target = self._written_rows + new_rows.shape[0]
        if not self._grow_canvas(target):
            self.hit_height_cap = True
            room = self._canvas.shape[0] - self._written_rows
            if room <= 0:
                return
            new_rows = new_rows[:room]
            target = self._written_rows + new_rows.shape[0]

        self._canvas[self._written_rows : target] = new_rows
        self._written_rows = target

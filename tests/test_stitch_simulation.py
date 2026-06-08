"""
Simulation harness that PROVES the scrolling-capture stitch algorithm without a
live screen.

We cannot do real screen capture headlessly. So instead we:

  1. Synthesize a tall, content-rich "page" image (text-like rows, gradients,
     shapes) that is unique top-to-bottom (so any doubling or gap is detectable).
  2. Render synthetic "capture frames" by sliding a fixed-size viewport down that
     page at VARYING step sizes (simulating scroll momentum), and overlay a
     FIXED sticky-header band on top of every frame (simulating a toolbar that
     does not scroll).
  3. Feed those frames to the REAL ScrollStitcher (the exact code the app uses).
  4. Assert the reconstructed tall image matches the original page:
        * correct total height (no missing/extra rows beyond a small tolerance),
        * the sticky header appears exactly once (at the very top),
        * high structural similarity to ground truth (no doubled rows, no gaps),
        * sub-pixel and large steps both handled,
        * bottom-of-content auto-detected (offset -> 0 => stop).

Run:  python -m pytest tests/test_stitch_simulation.py -v
  or  python tests/test_stitch_simulation.py        (prints a report)
"""

from __future__ import annotations

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scrollsnap.stitch.stitcher import ScrollStitcher, StitchConfig, detect_sticky_header


# --------------------------------------------------------------------------- #
# Synthetic content generation
# --------------------------------------------------------------------------- #

def make_tall_page(height: int = 3000, width: int = 800, seed: int = 7) -> np.ndarray:
    """Build a tall, vertically-unique page so doubling/gaps are detectable."""
    rng = np.random.default_rng(seed)
    page = np.full((height, width, 3), 255, np.uint8)

    # Faux text lines: each row-band gets a distinct pattern keyed to its y, so
    # no two horizontal slices look alike.
    y = 10
    line = 0
    while y < height - 30:
        line += 1
        # a unique "barcode" per line derived from the line index
        pat = ((np.arange(width) * (line * 13 + 7)) % 256).astype(np.uint8)
        thickness = 8 + (line % 5)
        color_shift = (line * 37) % 200
        block = np.stack(
            [
                (pat // 2 + color_shift) % 256,
                (pat + color_shift) % 256,
                (255 - pat) % 256,
            ],
            axis=-1,
        ).astype(np.uint8)
        page[y : y + thickness, 20 : width - 20] = block[20 : width - 20]
        # a little random punctuation block to add 2D structure
        bx = int(rng.integers(20, width - 120))
        page[y : y + thickness, bx : bx + 60] = (color_shift, 255 - color_shift, 128)
        # thin tinted separator on the gap rows so NO row is pure-white/static
        # (a real list/document rarely has perfectly identical blank bands that
        # align to a fixed scroll step) — keeps every row uniquely identifiable.
        gap = 4 + (line % 3)
        sep_tint = ((np.arange(width) * (line * 5 + 3)) % 40 + 200).astype(np.uint8)
        for gy in range(y + thickness, min(y + thickness + gap, height)):
            page[gy, :, 0] = sep_tint
            page[gy, :, 1] = (sep_tint // 2 + line) % 256
            page[gy, :, 2] = 230
        y += thickness + gap

    return page


def make_header(width: int = 800, height: int = 90) -> np.ndarray:
    """A distinctive sticky-header/toolbar band (constant across all frames).

    Filled with structure to its very bottom edge and a hard high-contrast
    boundary on the last row, so the header/body boundary is unambiguous (a real
    toolbar likewise has a visible bottom border, not blank gutter)."""
    hdr = np.zeros((height, width, 3), np.uint8)
    # vertical gradient background so every header row has horizontal structure
    for y in range(height):
        hdr[y, :] = (40 + (y * 2) % 60, 44, 52 + (y % 40))
    # "buttons" spanning most of the height
    for i, x in enumerate(range(20, width - 100, 120)):
        c = ((90 + i * 20) % 120, 130, 200)
        hdr[8 : height - 6, x : x + 90] = c
    hdr[:3, :] = (10, 10, 10)
    # hard bottom border (the toolbar's separator line) on the final rows
    hdr[-3:, :] = (220, 60, 60)
    return hdr


def render_frames(
    page: np.ndarray,
    header: np.ndarray,
    viewport_h: int,
    steps,
):
    """Slide a viewport down `page`, prepend the fixed `header` to each frame.

    `steps` is an iterable of integer/float scroll deltas (rows). Sub-pixel
    steps are realised by nearest-row sampling here (a real screen also only
    has whole device pixels, but momentum makes the *effective* per-frame delta
    vary — which is exactly what we're testing the matcher against).

    Returns (frames, scroll_positions). The visible BODY height per frame is
    viewport_h - header_h.
    """
    H, W, _ = page.shape
    hh = header.shape[0]
    body_h = viewport_h - hh
    frames = []
    positions = []
    pos = 0.0
    max_pos = H - body_h

    def _capture(p):
        top = int(round(p))
        body = page[top : top + body_h, :, :]
        if body.shape[0] < body_h:
            pad = body_h - body.shape[0]
            body = np.vstack([body, np.repeat(body[-1:], pad, axis=0)])
        frame = np.vstack([header, body])
        frames.append(np.ascontiguousarray(frame))
        positions.append(p)

    # Capture the FIRST frame at the very top (pos 0), like a real capture which
    # grabs frame 0 before any scroll, then scrolls and grabs each subsequent.
    _capture(0.0)

    for s in steps:
        pos = min(pos + s, max_pos)
        top = int(round(pos))
        body = page[top : top + body_h, :, :]
        if body.shape[0] < body_h:  # clamp at bottom — pad by repeating last row
            pad = body_h - body.shape[0]
            body = np.vstack([body, np.repeat(body[-1:], pad, axis=0)])
        frame = np.vstack([header, body])
        frames.append(np.ascontiguousarray(frame))
        positions.append(pos)
        if pos >= max_pos:
            # add a couple identical frames so bottom-detection can trigger
            frames.append(np.ascontiguousarray(frame.copy()))
            positions.append(pos)
            frames.append(np.ascontiguousarray(frame.copy()))
            positions.append(pos)
            break
    return frames, positions, hh, body_h


# --------------------------------------------------------------------------- #
# Comparison helpers
# --------------------------------------------------------------------------- #

def row_match_ratio(a: np.ndarray, b: np.ndarray, tol: float = 6.0) -> float:
    """Fraction of rows in `a` that closely match the aligned row in `b`."""
    n = min(a.shape[0], b.shape[0])
    a = a[:n].astype(np.int16)
    b = b[:n].astype(np.int16)
    per_row = np.abs(a - b).mean(axis=(1, 2))
    return float((per_row <= tol).mean())


def best_alignment_diff(recon_body: np.ndarray, page: np.ndarray) -> tuple[int, float]:
    """Find where recon_body best aligns within page (it should be at y=0) and
    return (offset, mean_abs_diff_over_overlap). Confirms no doubling: a doubled
    stitch would not align cleanly to the linear page anywhere."""
    rb = recon_body.astype(np.int16)
    n = rb.shape[0]
    best_off, best_diff = 0, 1e9
    # The reconstruction should start at page row 0; search a small window.
    for off in range(0, 8):
        seg = page[off : off + n].astype(np.int16)
        m = min(seg.shape[0], n)
        d = np.abs(rb[:m] - seg[:m]).mean()
        if d < best_diff:
            best_diff, best_off = d, off
    return best_off, best_diff


# --------------------------------------------------------------------------- #
# The actual test scenarios
# --------------------------------------------------------------------------- #

SCENARIOS = {
    "uniform_medium": [40] * 70,
    "variable_momentum": (
        [12, 60, 95, 30, 70, 18, 110, 45, 88, 22, 64, 130, 9, 77, 41] * 6
    ),
    "subpixel_small": [7.4, 6.6, 7.0, 6.5, 7.9, 6.1] * 80,
    "large_steps": [150, 180, 120, 200, 90, 170] * 14,
}


def run_scenario(name: str, steps, verbose: bool = True) -> dict:
    page = make_tall_page(height=3200, width=760, seed=11)
    header = make_header(width=760, height=88)
    viewport_h = 520

    frames, positions, hh, body_h = render_frames(page, header, viewport_h, steps)

    cfg = StitchConfig(match_band=220, max_canvas_height=40000)
    st = ScrollStitcher(cfg)
    used = 0
    for f in frames:
        st.add_frame(f)
        used += 1
        if st.reached_bottom:
            break
    res = st.result()

    recon = res.image
    # The reconstruction = [header once] + [body content from page top..reached].
    # Split off the header rows.
    detected_header = res.header_height
    body = recon[detected_header:]

    # Ground-truth body span actually captured: from page row 0 down to the last
    # scroll position + body_h.
    reached = int(round(positions[-1])) + body_h
    reached = min(reached, page.shape[0])
    gt_body = page[0:reached]

    # Metrics
    align_off, align_diff = best_alignment_diff(body, page)
    rmr = row_match_ratio(body, page[align_off:], tol=8.0)
    height_err = abs(body.shape[0] - gt_body.shape[0])
    height_err_pct = 100.0 * height_err / max(gt_body.shape[0], 1)

    # Header-once check: the header band should NOT reappear deeper in the image.
    header_band = recon[:detected_header] if detected_header > 0 else None
    dup_header_found = False
    if header_band is not None and detected_header >= 8:
        hb = header_band.astype(np.int16)
        step = max(8, detected_header // 2)
        for y in range(detected_header + 10, recon.shape[0] - detected_header, step):
            seg = recon[y : y + detected_header].astype(np.int16)
            if seg.shape[0] == detected_header:
                if np.abs(seg - hb).mean() < 3.0:
                    dup_header_found = True
                    break

    result = {
        "scenario": name,
        "frames_used": used,
        "frames_total": len(frames),
        "reached_bottom": res.reached_bottom,
        "detected_header": detected_header,
        "expected_header": hh,
        "recon_height": recon.shape[0],
        "body_height": body.shape[0],
        "gt_body_height": gt_body.shape[0],
        "height_err_px": height_err,
        "height_err_pct": round(height_err_pct, 3),
        "align_offset": align_off,
        "align_mean_abs_diff": round(align_diff, 3),
        "row_match_ratio": round(rmr, 4),
        "dup_header_found": dup_header_found,
        "total_offset": round(res.total_offset, 2),
        "hit_cap": res.hit_height_cap,
        "warnings": res.warnings,
    }
    if verbose:
        print(f"\n=== {name} ===")
        for k, v in result.items():
            if k == "warnings":
                print(f"  warnings: {len(v)}")
            else:
                print(f"  {k}: {v}")
    return result


# --- pytest entry points ---------------------------------------------------- #

def _assert_scenario(r: dict):
    # Header detected within a couple px of truth (or exactly).
    assert abs(r["detected_header"] - r["expected_header"]) <= 4, (
        f"{r['scenario']}: header {r['detected_header']} vs {r['expected_header']}"
    )
    # Header painted exactly once.
    assert not r["dup_header_found"], f"{r['scenario']}: sticky header duplicated"
    # Bottom auto-detected.
    assert r["reached_bottom"], f"{r['scenario']}: bottom not detected"
    # Height reconstructed within 2% (no big gaps or doubled blocks).
    assert r["height_err_pct"] <= 2.0, (
        f"{r['scenario']}: height error {r['height_err_pct']}% too high"
    )
    # Body aligns to the linear page (proves no doubling/scramble).
    assert r["align_mean_abs_diff"] < 6.0, (
        f"{r['scenario']}: poor alignment, mean abs diff {r['align_mean_abs_diff']}"
    )
    # Vast majority of rows match ground truth.
    assert r["row_match_ratio"] >= 0.95, (
        f"{r['scenario']}: only {r['row_match_ratio']*100:.1f}% rows match"
    )


def test_uniform_medium():
    _assert_scenario(run_scenario("uniform_medium", SCENARIOS["uniform_medium"]))


def test_variable_momentum():
    _assert_scenario(run_scenario("variable_momentum", SCENARIOS["variable_momentum"]))


def test_subpixel_small():
    _assert_scenario(run_scenario("subpixel_small", SCENARIOS["subpixel_small"]))


def test_large_steps():
    _assert_scenario(run_scenario("large_steps", SCENARIOS["large_steps"]))


def test_header_detection_unit():
    """Direct unit check of sticky-header detector."""
    page = make_tall_page(2000, 600, seed=3)
    header = make_header(600, 70)
    frames, _pos, hh, _bh = render_frames(page, header, 460, [50, 50, 50, 50])
    detected = detect_sticky_header(frames, StitchConfig())
    assert abs(detected - hh) <= 4, f"header {detected} vs {hh}"


if __name__ == "__main__":
    print("ScrollSnap stitch simulation harness")
    print("=" * 60)
    all_results = []
    failures = []
    for name, steps in SCENARIOS.items():
        r = run_scenario(name, steps)
        all_results.append(r)
        try:
            _assert_scenario(r)
            print(f"  -> PASS")
        except AssertionError as e:
            print(f"  -> FAIL: {e}")
            failures.append((name, str(e)))

    # header unit
    try:
        test_header_detection_unit()
        print("\nheader_detection_unit -> PASS")
    except AssertionError as e:
        print(f"\nheader_detection_unit -> FAIL: {e}")
        failures.append(("header_detection_unit", str(e)))

    print("\n" + "=" * 60)
    if failures:
        print(f"{len(failures)} FAILURE(S):")
        for n, m in failures:
            print(f"  - {n}: {m}")
        sys.exit(1)
    print("ALL STITCH SIMULATION CHECKS PASSED")
    sys.exit(0)

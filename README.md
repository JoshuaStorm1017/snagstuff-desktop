# ScrollSnap Desktop

A **local, macOS-first** screen-capture app — a Snagit replacement for **any**
application, not just web pages. Runs entirely on your machine: no servers, no
accounts, no telemetry.

The headline feature is **scrolling capture of any window** (browser, Excel,
Slack, a PDF, a long native list) stitched into one tall image — done the way
Snagit's *panoramic* mode works, by capturing a fixed region repeatedly while
content scrolls and aligning the frames by **image analysis** (a desktop app
exposes no scroll-height to query, so the overlap is measured, not assumed).

## What it does

- ⭐ **Scrolling capture (Auto)** — pick a scrollable region; the app sends
  scroll-wheel events in small steps, grabs a frame after each, detects how far
  the content moved between frames, and stitches a tall image. Stops
  automatically when it reaches the bottom.
- ⭐ **Scrolling capture (Manual / panoramic)** — pick a region, then *you*
  scroll at your own pace while it captures; stop with a hotkey. The fallback
  for apps where synthetic scroll doesn't work.
- **Region capture** — transparent full-screen overlay, drag a rectangle with a
  live `W × H` readout and a magnifier loupe; `Esc` cancels.
- **Window capture** — pick from a list of on-screen windows (Quartz).
- **Full-screen capture** — capture a display (multi-monitor aware).
- **Annotation editor** — arrow, box, ellipse, line, text, auto-numbered step
  badges, highlight, blur/pixelate redaction, crop, color + stroke, select/move,
  undo/redo. Export **bakes annotations into the PNG at native resolution**.
- **Output** — copy to clipboard as PNG (via NSPasteboard) and/or save a
  timestamped `scrollsnap-YYYYMMDD-HHMMSS.png` to a configurable folder.
- **Global hotkeys** (see below).

## The scrolling-stitch algorithm (the core)

Between consecutive frames the engine measures the vertical scroll offset with
**normalized cross-correlation** (`cv2.matchTemplate`, `TM_CCOEFF_NORMED`) of a
band from the bottom of the previous frame against the next frame, refined to
**sub-pixel** precision by parabolic interpolation of the correlation peak. It:

- handles **variable step sizes** (scroll momentum) — every offset is measured,
  never assumed constant;
- detects a **non-scrolling sticky header / toolbar** at the top (the contiguous
  band of rows that stay static across frames), excludes it from the motion
  match, and **paints it exactly once**;
- accumulates fractional offsets in an absolute page-coordinate model so only the
  genuinely new (non-overlapping) rows are appended — **no doubling, no gaps**;
- keeps native/Retina (2×) device pixels consistent end to end;
- detects the **bottom of content** (offset → 0 across consecutive frames) and
  stops; caps total height as a safety valve so it never hangs.

This is proven by a simulation harness (below) — not a naive end-to-end paste.

## Requirements

- **macOS** (Apple Silicon or Intel). Core logic is cross-platform, but window
  capture, the image clipboard, and Retina scale use mac-native APIs.
- **Python 3.11+** recommended (3.9+ works).

## Install & run

```bash
cd ~/Projects/scrollsnap-desktop

# one-shot: creates .venv, installs deps, launches
./run.sh
```

…or manually:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
python -m scrollsnap
```

The save folder defaults to `~/Pictures/ScrollSnap` (created on first run) and is
configurable in the app.

## macOS permissions (required)

ScrollSnap needs **Screen Recording** permission to grab the screen. The app
detects when it's missing and shows instructions in the main window.

1. **System Settings → Privacy & Security → Screen Recording**
2. Enable the toggle for the app that runs ScrollSnap — your **terminal**
   (Terminal / iTerm / Warp) or the **Python** host.
3. **Quit and relaunch** that terminal (and ScrollSnap) for it to take effect.

For **global hotkeys** and **auto-scroll** (synthetic input) you also need:

- **Privacy & Security → Accessibility** → enable your terminal / Python.
- **Privacy & Security → Input Monitoring** → enable your terminal / Python.

Without Accessibility/Input Monitoring, the app still runs — hotkeys and
auto-scroll just won't fire (use the on-screen buttons and **Manual** scroll
mode).

## Hotkeys (defaults)

Chosen to avoid clashing with the macOS screenshot shortcuts ⌘⇧3 / ⌘⇧4 / ⌘⇧5.

| Action                     | Default        |
| -------------------------- | -------------- |
| Region capture             | `⌘ ⇧ 2`        |
| Window capture             | `⌘ ⇧ 6`        |
| Full-screen capture        | `⌘ ⇧ 7`        |
| Scrolling capture (auto)   | `⌘ ⇧ 8`        |
| Stop a manual/auto capture | `⌘ ⇧ 9`        |

They're stored in `~/.config/scrollsnap-desktop/config.json` and can be edited
there.

## Verifying the stitch quality (no live screen needed)

The scroll-capture quality is proven by a **simulation harness** that generates
synthetic scrolling frames from a tall, vertically-unique test page — at uniform,
variable-momentum, sub-pixel, and large step sizes, each with a fixed sticky
header band — runs the **real** offset-detection + stitch, and asserts the
reconstruction matches the original (correct height, header painted once, no
doubled rows, no gaps).

```bash
.venv/bin/python tests/test_stitch_simulation.py
# or the whole suite:
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest tests/ -q
```

Representative passing output (all scenarios): detected header 88/88,
`reached_bottom: True`, height error ≤ 0.03%, `row_match_ratio` 0.96–1.00,
`dup_header_found: False`.

## Known limitations

- **Synthetic auto-scroll may not work in every app.** Some apps, VMs, or remote
  sessions ignore injected scroll-wheel events. **Use Manual / panoramic mode**:
  you scroll, ScrollSnap stitches.
- **Cannot capture DRM / secure windows** (e.g. some DRM video, certain password
  fields). The OS returns a blank/black frame; the app warns instead of
  producing a corrupt image.
- **Auto-scroll pacing matters.** Very fast flings or heavy lazy-loading content
  can outrun the capture; increase the frame delay / decrease the scroll step in
  Settings, or use Manual mode.
- **Headless verification.** The GUI and live screen capture can't be exercised
  on a headless CI box; they rest on the simulation harness + offscreen
  widget-construction tests. Real-world capture should be QA'd on a Mac.

## Out of scope (v1) — architected for later

Video/screen recording, GIF export, OCR / grab-text, AI features, templates,
cloud sharing, Windows/Linux polish. Capture modes and editor tools are pluggable
so these can be added.

## Project layout

```
scrollsnap/
  app.py               entry point (python -m scrollsnap)
  config.py            local JSON settings (save dir, hotkeys, retina mode)
  imageutil.py         ndarray <-> QImage <-> PNG helpers
  stitch/stitcher.py   ⭐ the scrolling-capture stitch engine
  capture/
    screen.py          mss full/region grabs + monitor enumeration + DPI scale
    scrolling.py       auto + manual scroll-capture orchestration
    inputs.py          pyautogui scroll + mss grab backends
  platform/macos.py    Quartz window list/capture, permission, NSPasteboard
  editor/
    items.py           annotation primitives (draw + bake)
    editor.py          interactive canvas + native-resolution export
  ui/
    main_window.py     capture modes, settings, progress, threading
    overlay.py         transparent region-select overlay + loupe
    editor_window.py   editor toolbar + copy/save
    hotkeys.py         global hotkeys (pynput) -> Qt signals
tests/
  test_stitch_simulation.py    ⭐ proves the stitch algorithm
  test_scroll_orchestration.py auto + manual capture engine (synthetic I/O)
  test_editor_export.py        native-resolution annotation bake
requirements.txt
run.sh
```

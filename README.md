# SnagStuff Desktop

A free, open-source Snagit alternative for any app — scrolling screen capture on macOS and Windows, 100% local.

A **local, cross-platform** (macOS + Windows) screen-capture app — a Snagit
replacement for **any** application, not just web pages. Runs entirely on your
machine: no servers, no accounts, no telemetry.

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
- **Window capture** — pick from a list of on-screen windows (Quartz on macOS,
  win32 `PrintWindow` on Windows — which can grab even occluded windows).
- **Full-screen capture** — capture a display (multi-monitor aware).
- **Annotation editor** — arrow, box, ellipse, line, text, auto-numbered step
  badges, highlight, blur/pixelate redaction, crop, color + stroke, select/move,
  undo/redo. Export **bakes annotations into the PNG at native resolution**.
- **Output** — copy to clipboard as an image (NSPasteboard on macOS,
  `win32clipboard` CF_DIB on Windows) and/or save a timestamped
  `snagstuff-YYYYMMDD-HHMMSS.png` to a configurable folder.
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

## Platform support

SnagStuff runs on **macOS** and **Windows**. The core (scrolling-stitch engine,
region/full-screen grabs via `mss`, the editor, hotkeys, auto-scroll) is shared;
only window enumeration/capture, the image clipboard, and the permission
preflight are OS-specific, and they all sit behind a single abstraction
(`snagstuff/platform/`). The package also imports on **Linux** as a graceful
fallback (OS-specific features report "unavailable").

| Feature                         | macOS                         | Windows                          | Linux (fallback) |
| ------------------------------- | ----------------------------- | -------------------------------- | ---------------- |
| ⭐ Scrolling stitch (auto+manual) | ✅                            | ✅                               | ✅ (engine)      |
| Region capture                  | ✅ (mss)                       | ✅ (mss)                          | ✅ (mss)         |
| Full-screen capture             | ✅ (mss)                       | ✅ (mss)                          | ✅ (mss)         |
| Window enumeration + capture    | ✅ Quartz                      | ✅ win32 `PrintWindow`            | ❌ → use Region  |
| Image clipboard (copy)          | ✅ NSPasteboard                | ✅ `win32clipboard` (CF_DIB)      | ❌ → use Save    |
| Global hotkeys / auto-scroll    | ✅ (needs perms, below)        | ✅                               | ⚠ depends        |
| Screen-recording permission     | required (preflight + guide)  | not applicable (no-op)           | not applicable   |

> **Backend selection is automatic** at import: `darwin` → `platform/macos.py`,
> `win32` → `platform/windows.py`, otherwise `platform/base.py`.

- **Python 3.11+** recommended (3.9+ works).

## Install & run

### macOS

```bash
cd /path/to/snagstuff-desktop

# one-shot: creates .venv, installs deps, launches
./run.sh
```

### Windows

```bat
cd \path\to\snagstuff-desktop

REM one-shot: creates .venv, installs deps, launches
run.bat
```

### Manual (either OS)

```bash
python3 -m venv .venv
# macOS / Linux:
source .venv/bin/activate
# Windows (PowerShell): .venv\Scripts\Activate.ps1
#         (cmd.exe):    .venv\Scripts\activate.bat

pip install --upgrade pip
pip install -r requirements.txt      # installs only the deps for your OS
python -m snagstuff
```

`requirements.txt` uses environment markers, so `pyobjc*` installs only on macOS
and `pywin32` only on Windows. The save folder defaults to `~/Pictures/SnagStuff`
(created on first run) and is configurable in the app.

## macOS permissions (required)

SnagStuff needs **Screen Recording** permission to grab the screen. The app
detects when it's missing and shows instructions in the main window.

1. **System Settings → Privacy & Security → Screen Recording**
2. Enable the toggle for the app that runs SnagStuff — your **terminal**
   (Terminal / iTerm / Warp) or the **Python** host.
3. **Quit and relaunch** that terminal (and SnagStuff) for it to take effect.

For **global hotkeys** and **auto-scroll** (synthetic input) you also need:

- **Privacy & Security → Accessibility** → enable your terminal / Python.
- **Privacy & Security → Input Monitoring** → enable your terminal / Python.

Without Accessibility/Input Monitoring, the app still runs — hotkeys and
auto-scroll just won't fire (use the on-screen buttons and **Manual** scroll
mode).

## Windows permissions

Windows has **no per-app screen-recording permission gate**, so there's nothing
to enable — capture, window enumeration, clipboard, hotkeys and auto-scroll work
out of the box. (Some hardened/secure surfaces still return black; see
limitations.)

## Hotkeys (defaults)

On macOS the modifier is **⌘** (chosen to avoid the system screenshot shortcuts
⌘⇧3 / ⌘⇧4 / ⌘⇧5). On **Windows/Linux** the same bindings use **Ctrl** instead of
⌘ (e.g. `Ctrl ⇧ 2`), chosen to avoid the Win+Shift+S Snipping Tool shortcut.

| Action                     | macOS    | Windows / Linux |
| -------------------------- | -------- | --------------- |
| Region capture             | `⌘ ⇧ 2`  | `Ctrl ⇧ 2`      |
| Window capture             | `⌘ ⇧ 6`  | `Ctrl ⇧ 6`      |
| Full-screen capture        | `⌘ ⇧ 7`  | `Ctrl ⇧ 7`      |
| Scrolling capture (auto)   | `⌘ ⇧ 8`  | `Ctrl ⇧ 8`      |
| Stop a manual/auto capture | `⌘ ⇧ 9`  | `Ctrl ⇧ 9`      |

They're stored in `~/.config/snagstuff-desktop/config.json` and can be edited
there.

## Verifying the stitch quality (no live screen needed)

The scroll-capture quality is proven by **two** harnesses that run the **real**
`stitcher.py` (the exact code the app ships) and never tell it the scroll offsets
— it must recover them by correlation:

1. **Simulation harness** (`tests/test_stitch_simulation.py`) — synthetic
   vertically-unique frames at uniform, variable-momentum, sub-pixel, and large
   step sizes, each with a fixed sticky header. Asserts correct height, header
   painted once, no doubled rows, no gaps.
2. **Real-content harness** (`tests/test_stitch_realcontent.py`) — a tall,
   *rendered* two-column document (actual text, headings, rules, figure blocks)
   plus a fixed toolbar band, sliced into overlapping frames at variable step
   sizes. Runs the stitcher, reconstructs, and asserts near-pixel-perfect match
   (header detected 96/96, height error ≈ 0.02%, the alignment minimum is sharp
   — best-offset diff ≈ 2.3 vs ≈ 15.6 one row off, proving no doubling). It
   **saves the stitched PNG to `verification/`** so you can eyeball it:
   - `verification/stitched_real.png` — the assembled tall image.
   - `verification/stitched_real_sidebyside.png` — original page next to the
     reconstruction.

```bash
# macOS / Linux
.venv/bin/python tests/test_stitch_simulation.py
.venv/bin/python tests/test_stitch_realcontent.py
# whole suite, headless:
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest tests/ -q
```

```bat
REM Windows
.venv\Scripts\python tests\test_stitch_realcontent.py
set QT_QPA_PLATFORM=offscreen && .venv\Scripts\python -m pytest tests\ -q
```

## Known limitations

- **Synthetic auto-scroll may not work in every app.** Some apps, VMs, or remote
  sessions ignore injected scroll-wheel events. **Use Manual / panoramic mode**:
  you scroll, SnagStuff stitches.
- **Cannot capture DRM / secure windows** (e.g. some DRM video, certain password
  fields). The OS returns a blank/black frame; the app warns instead of
  producing a corrupt image.
- **Auto-scroll pacing matters.** Very fast flings or heavy lazy-loading content
  can outrun the capture; increase the frame delay / decrease the scroll step in
  Settings, or use Manual mode.
- **Headless verification.** The GUI and live screen capture can't be exercised
  on a headless CI box; they rest on the simulation + real-content harnesses and
  offscreen widget-construction tests. **Live capture must be QA'd on the real
  OS** — the macOS Quartz/NSPasteboard paths on a Mac, and the Windows
  win32/PrintWindow/clipboard paths on a real Windows box.

## Out of scope (v1) — architected for later

Video/screen recording, GIF export, OCR / grab-text, AI features, templates,
cloud sharing, Linux window-capture/clipboard parity. Capture modes and editor
tools are pluggable so these can be added.

## Project layout

```
snagstuff/
  app.py               entry point (python -m snagstuff)
  config.py            local JSON settings (save dir, OS-aware hotkeys, retina)
  imageutil.py         ndarray <-> QImage <-> PNG helpers
  stitch/stitcher.py   ⭐ the scrolling-capture stitch engine (OS-independent)
  capture/
    screen.py          mss full/region grabs + monitor enumeration + DPI scale
    scrolling.py       auto + manual scroll-capture orchestration
    inputs.py          pyautogui scroll + mss grab backends (cross-platform)
  platform/            ⭐ cross-platform OS abstraction
    __init__.py        selects backend by OS; stable function-level API
    macos.py           Quartz window list/capture, permission, NSPasteboard
    windows.py         win32 EnumWindows + PrintWindow capture, win32clipboard
    base.py            shared WindowInfo + graceful no-op fallback (Linux)
  editor/
    items.py           annotation primitives (draw + bake)
    editor.py          interactive canvas + native-resolution export
  ui/
    main_window.py     capture modes, settings, progress, threading
    overlay.py         transparent region-select overlay + loupe
    editor_window.py   editor toolbar + copy/save
    hotkeys.py         global hotkeys (pynput) -> Qt signals
tests/
  test_stitch_simulation.py    ⭐ proves the stitch algorithm (synthetic)
  test_stitch_realcontent.py   ⭐ real rendered-document stitch + saved PNG
  test_scroll_orchestration.py auto + manual capture engine (synthetic I/O)
  test_editor_export.py        native-resolution annotation bake
verification/
  stitched_real.png            saved real-content stitch (eyeball evidence)
  stitched_real_sidebyside.png original vs. reconstruction
requirements.txt
run.sh                 macOS launcher
run.bat                Windows launcher
```

# ScrollSnap Desktop — Spec (v1)

A **local Python desktop app** (macOS-first) that replaces Snagit's capture workflow for
ANY application — not just web pages. The headline feature is **scrolling capture of any
window** (browser, Excel, Slack, a PDF, a long native list), stitched into one tall image.
Plus region / window / full-screen capture, a light annotation editor, and save/copy.

> Context: Josh's employer pulled their Snagit licenses. He already has a Chrome-extension
> version (`~/Projects/scrollsnap`) for web pages. THIS one is the native desktop tool so he
> can capture non-browser apps too. Runs entirely locally on his Mac. No servers, no accounts.

## Platform & constraints
- **macOS first** (Josh is on macOS / Apple Silicon, darwin). Keep core logic cross-platform
  where it's free, but it's fine to use mac-native APIs (Quartz, NSPasteboard) for capture,
  clipboard, and window picking. Document mac as the supported target.
- **Pure local.** No network calls, no telemetry, no accounts. Everything on-device.
- **macOS Screen Recording permission** is REQUIRED to grab the screen. The app must detect
  when it's missing and show a clear instruction (System Settings → Privacy & Security →
  Screen Recording → enable for Terminal/the Python host), not just fail silently.
- One-command setup: a `requirements.txt` (or `pyproject.toml`) + a `run.sh` / `python -m`
  entry point. Document exact steps in README. Prefer a venv.

## Tech stack (decided — don't re-litigate)
- **GUI:** PySide6 (Qt) — needed for the transparent full-screen region-selection overlay,
  the editor canvas, and a menu-bar/system-tray presence.
- **Screen capture:** `mss` for fast full/region frame grabs; `pyobjc`/Quartz
  (`CGWindowListCreateImage`) for per-window capture and window enumeration.
- **Scrolling-capture stitch:** `opencv-python` (cv2) + `numpy` — this is the core algorithm.
- **Auto-scroll input:** `pyautogui` (or pynput) to send scroll events for auto-scroll mode.
- **Global hotkeys:** `pynput`.
- **Image:** Pillow + numpy. **Clipboard (image):** NSPasteboard via pyobjc on mac.

## Core features (v1 — must ship)

### 1. ⭐ Scrolling capture of any window (the star — and the hard part)
A desktop tool CANNOT query a window's total scroll height (no DOM). So it must work like
Snagit's **panoramic** capture: capture a fixed region repeatedly while the content scrolls,
then figure out how far it moved BETWEEN frames by image analysis, and stitch.

Two modes:
- **Auto-scroll:** user picks the capture region (a scrollable pane) and a scroll point;
  the app sends scroll-wheel events in small steps, grabbing a frame after each, until the
  content stops changing (bottom reached — detected when a new frame ≈ identical to the last).
- **Manual / panoramic:** the app captures continuously while the USER scrolls at their own
  pace; stop on hotkey. (Fallback for apps where synthetic scroll doesn't work.)

**The stitch algorithm (do this properly — it's the whole point):**
- Between consecutive frames, compute the vertical (and if needed horizontal) **offset** using
  template matching / normalized cross-correlation / phase correlation on an overlap band
  (e.g. cv2.matchTemplate of a slice of frame N against frame N+1, or cv2.phaseCorrelate).
- Accumulate offsets to place each frame at the right Y on a tall output canvas; only append
  the NEW (non-overlapping) pixels so nothing is doubled.
- Be robust to: scroll-momentum variable step sizes, a sticky header/toolbar at the top of the
  window that DOESN'T scroll (detect the non-moving band and exclude it from the moving-content
  match + only paint it once), sub-pixel scroll, and reaching the bottom (stop when offset≈0).
- Handle Retina scale (frames come back at 2x device pixels — keep it consistent end to end).
- Cap at a sane max height with a warning; never hang.
This algorithm is the make-or-break. A naive "paste frames end to end" is NOT acceptable —
it must detect real overlap and align.

### 2. Region capture
Transparent full-screen overlay; drag a rectangle with a live dimensions readout, magnifier
loupe for pixel precision, Esc to cancel. Grab that region.

### 3. Window capture
List on-screen windows (Quartz) or click-to-pick a window; capture just that window.

### 4. Full-screen capture
Capture the active display (multi-monitor aware — let user pick or capture all).

### 5. Annotation editor (opens after any capture)
A Qt canvas editor showing the capture with: **arrow, rectangle, ellipse, line, text,
auto-numbered step badges (1,2,3…), highlight, blur/pixelate-to-redact, crop**, color +
stroke controls, select/move, **undo/redo**, delete. Export bakes annotations into the PNG.

### 6. Output
- **Copy to clipboard** (PNG, via NSPasteboard) — primary action.
- **Save** as PNG with timestamped filename (`scrollsnap-YYYYMMDD-HHMMSS.png`) to a
  configurable folder (default ~/Pictures/ScrollSnap or ~/Desktop).

### 7. Hotkeys (global, via pynput)
Scrolling capture · region · window · full-screen — sensible mac defaults (document them;
avoid clashing with macOS screenshot shortcuts ⌘⇧3/4/5).

### 8. UI
A small main window or menu-bar item with the capture modes as buttons, a settings area
(save folder, hotkeys, Retina scale), and a "capturing… frame N" progress indicator during
the scroll stitch. Clean and modern; dark-mode friendly.

## Out of scope for v1 (note as future)
Screen/video recording, GIF, OCR/grab-text, AI features, templates, cloud sharing. Windows/
Linux polish. Architect so capture modes + editor tools can be added later.

## Acceptance criteria (the agent MUST verify what it can, and be honest about what it can't)
1. App launches without import/runtime errors in a clean venv from `requirements.txt`
   (verify imports resolve; if PySide6/opencv can't run headless here, say so explicitly).
2. **Prove the stitch algorithm with a simulation harness** (like the extension build did):
   generate synthetic "scrolling" frames from a tall test image at varying step sizes incl.
   a fixed sticky header band, run the real offset-detection + stitch, and assert the
   reconstructed image matches the original (no doubling, no gaps, header painted once).
   Include the harness + its passing output.
3. Region/window/full-screen capture code paths are complete and import-clean.
4. Editor export bakes annotations into the PNG at native resolution.
5. README documents: what it is, macOS Screen Recording permission steps, exact install/run
   steps, hotkeys, and known limitations (synthetic scroll may not work in every app → use
   manual panoramic mode; can't capture DRM/secure windows).

Be explicit in the final report about what was actually run vs. only code-reviewed — the GUI
and live capture can't be exercised headlessly, so the scroll-capture quality rests on the
simulation harness + careful code, and Josh will do the real-world QA on his Mac. Initialize
git and commit locally (no remote; repos stay private/local).

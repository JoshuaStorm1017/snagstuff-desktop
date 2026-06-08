"""App configuration — persisted locally as JSON. No network, ever."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Dict

CONFIG_DIR = Path.home() / ".config" / "scrollsnap-desktop"
CONFIG_PATH = CONFIG_DIR / "config.json"


def _default_save_dir() -> str:
    pics = Path.home() / "Pictures" / "ScrollSnap"
    return str(pics)


@dataclass
class HotkeyConfig:
    # macOS-friendly defaults that do NOT clash with the system screenshot
    # shortcuts cmd+shift+3 / 4 / 5. We use cmd+shift+ a different letter set.
    region: str = "<cmd>+<shift>+2"
    window: str = "<cmd>+<shift>+6"
    fullscreen: str = "<cmd>+<shift>+7"
    scrolling: str = "<cmd>+<shift>+8"
    # press during a manual/panoramic scroll capture to stop:
    stop_capture: str = "<cmd>+<shift>+9"


@dataclass
class AppConfig:
    save_dir: str = field(default_factory=_default_save_dir)
    # Retina scale handling: "auto" lets capture keep native device pixels;
    # "downscale" exports at logical (1x) resolution.
    retina_mode: str = "auto"
    # auto-scroll wheel step (in scroll "clicks") per frame for auto mode
    auto_scroll_step: int = 3
    # delay between auto-scroll frames (seconds) — lets content settle/animate
    auto_scroll_delay: float = 0.35
    # max frames for an auto-scroll capture (safety)
    auto_scroll_max_frames: int = 400
    copy_to_clipboard_default: bool = True
    hotkeys: HotkeyConfig = field(default_factory=HotkeyConfig)

    @classmethod
    def load(cls) -> "AppConfig":
        if CONFIG_PATH.exists():
            try:
                data = json.loads(CONFIG_PATH.read_text())
                hk = HotkeyConfig(**data.pop("hotkeys", {}))
                cfg = cls(**data)
                cfg.hotkeys = hk
                return cfg
            except Exception:
                pass
        return cls()

    def save(self) -> None:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        data = asdict(self)
        CONFIG_PATH.write_text(json.dumps(data, indent=2))

    def ensure_save_dir(self) -> Path:
        p = Path(self.save_dir).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        return p

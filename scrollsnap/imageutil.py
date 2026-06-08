"""Image conversion helpers shared across capture, editor, and output.

Conventions:
  * Internally we pass numpy arrays. Capture from mss/Quartz gives BGRA or RGBA;
    we normalise to RGB (or RGBA) ndarrays.
  * PNG encode/decode goes through Pillow.
  * Qt conversions (QImage <-> ndarray) live here so the editor stays clean.
"""

from __future__ import annotations

import io
from typing import Optional

import numpy as np
from PIL import Image


def bgra_to_rgb(arr: np.ndarray) -> np.ndarray:
    """mss returns BGRA. Drop alpha, swap to RGB."""
    if arr.ndim == 3 and arr.shape[2] == 4:
        return arr[:, :, [2, 1, 0]]
    if arr.ndim == 3 and arr.shape[2] == 3:
        return arr[:, :, ::-1]
    return arr


def rgba_to_rgb(arr: np.ndarray, bg=(255, 255, 255)) -> np.ndarray:
    """Flatten RGBA onto a background to get RGB."""
    if arr.ndim == 3 and arr.shape[2] == 4:
        rgb = arr[:, :, :3].astype(np.float32)
        a = arr[:, :, 3:4].astype(np.float32) / 255.0
        bgcol = np.array(bg, np.float32)
        out = rgb * a + bgcol * (1 - a)
        return out.astype(np.uint8)
    return arr


def to_pil(arr: np.ndarray) -> Image.Image:
    if arr.ndim == 2:
        return Image.fromarray(arr, "L")
    if arr.shape[2] == 4:
        return Image.fromarray(arr, "RGBA")
    return Image.fromarray(arr, "RGB")


def encode_png(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    to_pil(arr).save(buf, format="PNG")
    return buf.getvalue()


def save_png(arr: np.ndarray, path) -> None:
    to_pil(arr).save(str(path), format="PNG")


def ndarray_to_qimage(arr: np.ndarray):
    """Convert an RGB/RGBA ndarray to a QImage (deep-copied, contiguous)."""
    from PySide6.QtGui import QImage  # local import: GUI only

    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    if arr.ndim == 2:
        fmt = QImage.Format_Grayscale8
        qimg = QImage(arr.data, w, h, w, fmt)
    elif arr.shape[2] == 3:
        fmt = QImage.Format_RGB888
        qimg = QImage(arr.data, w, h, 3 * w, fmt)
    else:
        fmt = QImage.Format_RGBA8888
        qimg = QImage(arr.data, w, h, 4 * w, fmt)
    return qimg.copy()


def qimage_to_ndarray(qimg) -> np.ndarray:
    """Convert a QImage to an (H, W, 4) RGBA ndarray."""
    from PySide6.QtGui import QImage  # local import

    qimg = qimg.convertToFormat(QImage.Format_RGBA8888)
    w, h = qimg.width(), qimg.height()
    ptr = qimg.constBits()
    arr = np.frombuffer(ptr, np.uint8, count=h * w * 4).reshape((h, w, 4)).copy()
    return arr

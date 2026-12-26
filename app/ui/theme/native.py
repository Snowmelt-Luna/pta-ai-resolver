"""Windows-only window chrome helpers for frameless windows (best effort)."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from app.infra.logger import logger

_DWMWA_WINDOW_CORNER_PREFERENCE = 33
_DWMWA_BORDER_COLOR = 34
_DWMWCP_ROUND = 2
_DWMWA_USE_IMMERSIVE_DARK_MODE = 20


def _hwnd(widget) -> int:
    try:
        return int(widget.winId())
    except Exception:  # noqa: BLE001
        return 0


def _dwm_set(hwnd: int, attribute: int, value: ctypes._SimpleCData) -> None:
    if sys.platform != "win32" or not hwnd:
        return
    try:
        dwmapi = ctypes.windll.dwmapi
        dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            ctypes.c_uint(attribute),
            ctypes.byref(value),
            ctypes.sizeof(value),
        )
    except Exception as exc:  # noqa: BLE001 - older Windows builds do not support these attrs
        logger.debug("DWM 属性设置失败 attr=%s: %s", attribute, exc)


def apply_window_chrome(widget, dark: bool = False, border_rgb: tuple[int, int, int] | None = None) -> None:
    """Round the corners (Win11) and keep the thin border visible in dark mode."""
    hwnd = _hwnd(widget)
    if not hwnd:
        return
    _dwm_set(hwnd, _DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.c_int(_DWMWCP_ROUND))
    _dwm_set(hwnd, _DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.c_int(1 if dark else 0))
    if border_rgb is not None:
        r, g, b = border_rgb
        color = ctypes.c_int(r | (g << 8) | (b << 16))
        _dwm_set(hwnd, _DWMWA_BORDER_COLOR, color)

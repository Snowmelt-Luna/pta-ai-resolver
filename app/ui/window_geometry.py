"""Default window geometry helpers.

The default window is **1920x1080 device pixels**: on a 100% display that is a
1920x1080 logical window, on a 150% display it is 1280x720 logical (which maps
to exactly 1920x1080 physical pixels).  The logical size is clamped to the
usable desktop area so the window can never open off-screen.
"""

from __future__ import annotations

from PyQt6.QtWidgets import QApplication

DEFAULT_WINDOW_WIDTH = 1920
DEFAULT_WINDOW_HEIGHT = 1080
MIN_WINDOW_WIDTH = 1100
MIN_WINDOW_HEIGHT = 690


def logical_default_size(
    device_pixel_ratio: float = 1.0,
    preferred: tuple[int, int] = (DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT),
) -> tuple[int, int]:
    """Logical window size that renders as ``preferred`` device pixels."""
    dpr = float(device_pixel_ratio or 1.0)
    if dpr <= 0:
        dpr = 1.0
    return max(1, int(round(preferred[0] / dpr))), max(1, int(round(preferred[1] / dpr)))


def default_window_size(
    available_width: int,
    available_height: int,
    device_pixel_ratio: float = 1.0,
    preferred: tuple[int, int] = (DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT),
) -> tuple[int, int]:
    """1920x1080 logical (at 100% DPI), converted for the screen DPR and clamped to its area."""
    width, height = logical_default_size(device_pixel_ratio, preferred)
    width = min(width, max(1, int(available_width)))
    height = min(height, max(1, int(available_height)))
    return int(width), int(height)


def primary_screen_size() -> tuple[int, int]:
    """Logical default window size for the primary screen (or 1920x1080 without one)."""
    screen = QApplication.primaryScreen()
    if screen is None:
        return DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT
    rect = screen.availableGeometry()
    return default_window_size(rect.width(), rect.height(), screen.devicePixelRatio())


def centered_position(available_x: int, available_y: int, available_width: int,
                      available_height: int, width: int, height: int) -> tuple[int, int]:
    """Top-left corner that centers a ``width x height`` window on the available rect."""
    x = int(available_x) + max(0, (int(available_width) - int(width)) // 2)
    y = int(available_y) + max(0, (int(available_height) - int(height)) // 2)
    return x, y

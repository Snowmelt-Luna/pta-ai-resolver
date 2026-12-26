"""Default window geometry helpers (1920x1080 preferred, clamped to the screen)."""

from __future__ import annotations

from PyQt6.QtWidgets import QApplication

DEFAULT_WINDOW_WIDTH = 1920
DEFAULT_WINDOW_HEIGHT = 1080
MIN_WINDOW_WIDTH = 1100
MIN_WINDOW_HEIGHT = 690


def default_window_size(
    available_width: int,
    available_height: int,
    preferred: tuple[int, int] = (DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT),
    minimum: tuple[int, int] = (MIN_WINDOW_WIDTH, MIN_WINDOW_HEIGHT),
) -> tuple[int, int]:
    """Preferred size clamped to the usable desktop area (never larger than the screen)."""
    width = min(int(preferred[0]), max(1, int(available_width)))
    height = min(int(preferred[1]), max(1, int(available_height)))
    width = max(int(minimum[0]), width) if available_width >= minimum[0] else width
    height = max(int(minimum[1]), height) if available_height >= minimum[1] else height
    return int(width), int(height)


def primary_screen_size() -> tuple[int, int]:
    """Usable size of the primary screen, or the preferred size without a screen."""
    screen = QApplication.primaryScreen()
    if screen is None:
        return DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT
    rect = screen.availableGeometry()
    return default_window_size(rect.width(), rect.height())


def centered_position(available_x: int, available_y: int, available_width: int,
                      available_height: int, width: int, height: int) -> tuple[int, int]:
    """Top-left corner that centers a ``width x height`` window on the available rect."""
    x = int(available_x) + max(0, (int(available_width) - int(width)) // 2)
    y = int(available_y) + max(0, (int(available_height) - int(height)) // 2)
    return x, y

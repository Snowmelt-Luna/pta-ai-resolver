"""Theme switching for QFluentWidgets shell + custom-painted pages.

``ThemeManager.apply`` is the only entry point that changes the active theme:
it updates the qfluentwidgets theme (so Fluent controls follow), sets the accent
colour and notifies custom widgets through ``theme_signals.changed``.
"""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal
from qfluentwidgets import Theme, isDarkTheme, qconfig, setTheme, setThemeColor

_ACCENT_LIGHT = "#4F46E5"
_ACCENT_DARK = "#818CF8"

_THEMES: dict[str, Theme] = {
    "AUTO": Theme.AUTO,
    "LIGHT": Theme.LIGHT,
    "DARK": Theme.DARK,
}


class ThemeSignals(QObject):
    changed = pyqtSignal(str)


theme_signals = ThemeSignals()


class ThemeManager:
    _mode = "AUTO"

    @classmethod
    def apply(cls, mode: str) -> Theme:
        mode = (mode or "AUTO").upper()
        if mode not in _THEMES:
            mode = "AUTO"
        cls._mode = mode
        setThemeColor(_ACCENT_DARK if mode == "DARK" else _ACCENT_LIGHT)
        theme = _THEMES[mode]
        setTheme(theme, save=False)
        theme_signals.changed.emit(mode)
        return theme

    @classmethod
    def current_mode(cls) -> str:
        return cls._mode

    @classmethod
    def is_dark(cls) -> bool:
        return isDarkTheme()


def remember_mode_from_settings(mode: str) -> None:
    """Record the persisted preference without triggering a re-style."""
    ThemeManager._mode = (mode or "AUTO").upper()


__all__ = ["ThemeManager", "theme_signals", "remember_mode_from_settings", "qconfig"]

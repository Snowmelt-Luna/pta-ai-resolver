"""Theme manager built on QFluentWidgets qconfig."""

from __future__ import annotations

from qfluentwidgets import Theme, qconfig, setTheme

_MODES = {"AUTO": Theme.AUTO, "LIGHT": Theme.LIGHT, "DARK": Theme.DARK}


class ThemeManager:
    @staticmethod
    def apply(mode: str) -> Theme:
        target = _MODES.get(mode.upper(), Theme.AUTO)
        setTheme(target, save=False)
        qconfig.set(qconfig.themeMode, target)
        return target

    @staticmethod
    def current_mode() -> str:
        return str(qconfig.get(qconfig.themeMode).value).upper()

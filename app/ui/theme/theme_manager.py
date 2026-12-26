"""Theme manager: applies QFluentWidgets theme and broadcasts change events."""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QWidget

from qfluentwidgets import Theme, qconfig, setTheme, setThemeColor

ACCENT = "#0EA5E9"
_MODES = {"AUTO": Theme.AUTO, "LIGHT": Theme.LIGHT, "DARK": Theme.DARK}

# Only styles pure Qt scrollbars; never overrides Fluent-drawn widgets.
_SCROLLBAR_QSS = """
QScrollBar:vertical {{
    background: transparent; width: 8px; margin: 2px 2px 2px 0;
}}
QScrollBar::handle:vertical {{
    background: rgba(148, 163, 184, 95); border-radius: 4px; min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{ background: rgba(14, 165, 233, 170); }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{
    background: transparent; height: 8px; margin: 0 2px 2px 2px;
}}
QScrollBar::handle:horizontal {{
    background: rgba(148, 163, 184, 95); border-radius: 4px; min-width: 28px;
}}
QScrollBar::handle:horizontal:hover {{ background: rgba(14, 165, 233, 170); }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
"""


class _ThemeSignals(QObject):
    """Emitted whenever the effective theme (light/dark) may have changed."""

    changed = pyqtSignal()


theme_signals = _ThemeSignals()


class ThemeManager:
    @staticmethod
    def apply(mode: str) -> Theme:
        target = _MODES.get(mode.upper(), Theme.AUTO)
        setThemeColor(ACCENT, save=False)
        setTheme(target, save=False)
        qconfig.set(qconfig.themeMode, target)
        theme_signals.changed.emit()
        return target

    @staticmethod
    def current_mode() -> str:
        return str(qconfig.get(qconfig.themeMode).value).upper()


def style_scrollbars(widget: QWidget) -> None:
    """Apply subtle rounded scrollbar styling to a pure-Qt view."""
    widget.setStyleSheet(_SCROLLBAR_QSS)


# Keep widgets in sync when the theme is flipped from anywhere (settings, system).
qconfig.themeChanged.connect(lambda _theme: theme_signals.changed.emit())

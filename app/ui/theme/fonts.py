"""Bundled HarmonyOS Sans SC loader with graceful fallback.

The three weights (Regular / Medium / Bold) live in ``app/resources/fonts`` and are
registered process-wide with :class:`QFontDatabase`.  When the files are missing or
fail to load, every helper falls back to the system UI font stack so the app stays
readable and never crashes because of typography.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PyQt6.QtGui import QFont, QFontDatabase

from app.infra.logger import logger

FONT_FAMILY = "HarmonyOS Sans SC"
_FONT_FILES = (
    "HarmonyOS_Sans_SC_Regular.ttf",
    "HarmonyOS_Sans_SC_Medium.ttf",
    "HarmonyOS_Sans_SC_Bold.ttf",
)
_FALLBACK_FAMILIES = ("Microsoft YaHei UI", "Segoe UI", "PingFang SC")
UI_FALLBACK_CSS = "'Microsoft YaHei UI', 'Segoe UI', sans-serif"

_loaded = False
_bundled = False


def fonts_dir() -> Path:
    """Directory holding the bundled font files (source checkout and PyInstaller)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        base = Path(meipass)
        internal = base / "_internal"
        return (internal if internal.is_dir() else base) / "app" / "resources" / "fonts"
    return Path(__file__).resolve().parents[2] / "resources" / "fonts"


def load_ui_fonts() -> bool:
    """Register bundled fonts once; returns ``True`` when the family is usable."""
    global _loaded, _bundled
    if _loaded:
        return _bundled
    _loaded = True
    directory = fonts_dir()
    loaded: list[str] = []
    for name in _FONT_FILES:
        path = directory / name
        if not path.is_file():
            logger.warning("字体文件缺失: %s", path)
            continue
        font_id = QFontDatabase.addApplicationFont(str(path))
        if font_id < 0:
            logger.warning("字体加载失败: %s", path)
            continue
        loaded.append(name)
    try:
        families = set(QFontDatabase.families())
    except Exception as exc:  # noqa: BLE001 - font database unavailable (no GUI)
        logger.warning("读取字体列表失败: %s", exc)
        families = set()
    _bundled = FONT_FAMILY in families and bool(loaded)
    if _bundled:
        logger.info("已加载字体 %s（%s 个字重）", FONT_FAMILY, len(loaded))
    else:
        logger.warning("未加载内置字体，回退到系统 UI 字体")
    return _bundled


def ui_family() -> str:
    """Preferred family name for ``QFont`` (falls back when the bundle is unavailable)."""
    return FONT_FAMILY if _bundled else _FALLBACK_FAMILIES[0]


def ui_font_stack() -> str:
    """CSS ``font-family`` stack used inside Qt style sheets and rich text."""
    if _bundled:
        return f"'{FONT_FAMILY}', " + UI_FALLBACK_CSS
    return UI_FALLBACK_CSS


def app_font(point_size: int = 10, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    """Font applied to the whole application (and as the default for new widgets)."""
    font = QFont(ui_family(), point_size)
    font.setWeight(weight)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return font


__all__ = [
    "FONT_FAMILY",
    "UI_FALLBACK_CSS",
    "app_font",
    "fonts_dir",
    "load_ui_fonts",
    "ui_family",
    "ui_font_stack",
]

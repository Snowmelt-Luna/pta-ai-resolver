"""Design tokens: the single source of truth for colour, type, spacing and radius.

Two full palettes (light/dark) are defined explicitly so every custom widget can
paint with exact, readable contrast regardless of the system palette.
"""

from __future__ import annotations

from dataclasses import dataclass

from qfluentwidgets import isDarkTheme

from app.ui.theme.fonts import ui_font_stack

FONT_UI = "HarmonyOS Sans SC"
FONT_STACK = "'HarmonyOS Sans SC', 'Microsoft YaHei UI', 'Segoe UI', sans-serif"


def font_stack() -> str:
    """Runtime font stack reflecting whether bundled fonts actually loaded."""
    return ui_font_stack()
FONT_MONO = "Cascadia Mono"
FONT_MONO_STACK = "'Cascadia Mono', 'Consolas', 'Courier New', monospace"

SPACE_XS = 4
SPACE_SM = 8
SPACE_MD = 12
SPACE_LG = 16
SPACE_XL = 24
SPACE_2XL = 32

RADIUS_SM = 6
RADIUS_MD = 8
RADIUS_LG = 10
RADIUS_XL = 14


@dataclass(frozen=True)
class Palette:
    name: str
    bg: str
    surface: str
    surface_alt: str
    hover: str
    current_line: str
    border: str
    border_strong: str
    track: str
    text: str
    text_secondary: str
    text_tertiary: str
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_soft: str
    on_accent: str
    success: str
    success_soft: str
    warning: str
    warning_soft: str
    danger: str
    danger_soft: str
    info: str
    info_soft: str
    code_bg: str
    code_border: str
    selection: str


@dataclass(frozen=True)
class SyntaxPalette:
    keyword: str
    string: str
    comment: str
    number: str
    builtin: str


LIGHT = Palette(
    name="light",
    bg="#F3F5F9",
    surface="#FFFFFF",
    surface_alt="#F6F8FB",
    hover="#EEF1F7",
    current_line="#EEF1FC",
    border="#E2E6EF",
    border_strong="#C9D0DD",
    track="#E6EAF2",
    text="#0F172A",
    text_secondary="#505C72",
    text_tertiary="#8793A8",
    accent="#4F46E5",
    accent_hover="#4338CA",
    accent_pressed="#3730A3",
    accent_soft="#EEF0FF",
    on_accent="#FFFFFF",
    success="#0E9F6E",
    success_soft="#E1F6EE",
    warning="#C2710C",
    warning_soft="#FDF0DC",
    danger="#DC3E42",
    danger_soft="#FDEBEC",
    info="#2563EB",
    info_soft="#E8F0FE",
    code_bg="#F7F8FC",
    code_border="#E2E6EF",
    selection="#D9E0FF",
)

DARK = Palette(
    name="dark",
    bg="#0B0E14",
    surface="#121722",
    surface_alt="#171D2A",
    hover="#1C2333",
    current_line="#1B2234",
    border="#222A3A",
    border_strong="#333E52",
    track="#1E2636",
    text="#E9EDF5",
    text_secondary="#9AA6BC",
    text_tertiary="#66728A",
    accent="#818CF8",
    accent_hover="#9AA4FB",
    accent_pressed="#6D78EE",
    accent_soft="#1E2542",
    on_accent="#0B0E14",
    success="#34D399",
    success_soft="#10291F",
    warning="#FBBF24",
    warning_soft="#2A2110",
    danger="#F87171",
    danger_soft="#2C1517",
    info="#60A5FA",
    info_soft="#132037",
    code_bg="#0E1420",
    code_border="#1E2636",
    selection="#2B3654",
)

_LIGHT_SYNTAX = SyntaxPalette(
    keyword="#6D28D9", string="#0B7A5A", comment="#8C99AE", number="#B45309", builtin="#1D4ED8"
)
_DARK_SYNTAX = SyntaxPalette(
    keyword="#C4A0FF", string="#6EE7B7", comment="#5B677C", number="#FDBA74", builtin="#93C5FD"
)


def palette() -> Palette:
    return DARK if isDarkTheme() else LIGHT


def syntax_palette() -> SyntaxPalette:
    return _DARK_SYNTAX if isDarkTheme() else _LIGHT_SYNTAX


@dataclass(frozen=True)
class Tone:
    label: str
    fg: str
    bg: str


def tone(kind: str) -> Tone:
    """Semantic colour pair for pills and dots."""
    pal = palette()
    tones = {
        "accepted": Tone("已通过", pal.success, pal.success_soft),
        "wrong": Tone("未通过", pal.danger, pal.danger_soft),
        "unanswered": Tone("未作答", pal.text_secondary, pal.surface_alt),
        "none": Tone("无记录", pal.text_tertiary, pal.surface_alt),
        "starred": Tone("已收藏", pal.warning, pal.warning_soft),
        "accent": Tone("进行中", pal.accent, pal.accent_soft),
        "info": Tone("信息", pal.info, pal.info_soft),
        "neutral": Tone("空闲", pal.text_secondary, pal.surface_alt),
    }
    return tones.get(kind, tones["neutral"])


def status_tone(problem_status: str) -> Tone:
    mapping = {
        "PROBLEM_ACCEPTED": "accepted",
        "PROBLEM_WRONG_ANSWER": "wrong",
        "PROBLEM_NO_ANSWER": "unanswered",
    }
    return tone(mapping.get(problem_status, "none"))


def scrollbar_qss() -> str:
    pal = palette()
    return (
        "QScrollBar:vertical { background: transparent; width: 10px; margin: 2px 2px 2px 0; }"
        f"QScrollBar::handle:vertical {{ background: {pal.border_strong}; min-height: 36px; border-radius: 4px; }}"
        f"QScrollBar::handle:vertical:hover {{ background: {pal.text_tertiary}; }}"
        "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
        "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }"
        "QScrollBar:horizontal { background: transparent; height: 10px; margin: 0 2px 2px 2px; }"
        f"QScrollBar::handle:horizontal {{ background: {pal.border_strong}; min-width: 36px; border-radius: 4px; }}"
        f"QScrollBar::handle:horizontal:hover {{ background: {pal.text_tertiary}; }}"
        "QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }"
        "QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }"
    )

"""Design tokens: single source of truth for colour, type, spacing and radii.

Layer 1 (base)   -> raw palette values
Layer 2 (semantic) -> role names consumed by UI code (surface / text / status)
Layer 3 (component) -> composite helpers built from semantic tokens
"""

from __future__ import annotations

from dataclasses import dataclass

from qfluentwidgets import isDarkTheme

# --- Layer 1: base palette ------------------------------------------------
BLUE_500 = "#0EA5E9"
BLUE_600 = "#0284C7"
GREEN_500 = "#10B981"
AMBER_500 = "#F59E0B"
RED_500 = "#EF4444"
PURPLE_500 = "#8B5CF6"


@dataclass(frozen=True)
class Palette:
    bg: str
    surface: str
    surface_alt: str
    border: str
    border_strong: str
    text: str
    text_secondary: str
    text_tertiary: str
    accent: str
    accent_soft: str
    success: str
    success_soft: str
    warning: str
    warning_soft: str
    danger: str
    danger_soft: str
    info: str
    info_soft: str
    code_bg: str
    current_line: str
    hover: str
    selection: str
    shadow: str


LIGHT = Palette(
    bg="#F5F6F8",
    surface="#FFFFFF",
    surface_alt="#FAFAFB",
    border="#E4E7EC",
    border_strong="#CBD2DC",
    text="#111827",
    text_secondary="#4B5563",
    text_tertiary="#8A93A0",
    accent=BLUE_600,
    accent_soft="rgba(14,165,233,26)",
    success="#059669",
    success_soft="rgba(16,185,129,30)",
    warning="#D97706",
    warning_soft="rgba(245,158,11,34)",
    danger="#DC2626",
    danger_soft="rgba(239,68,68,28)",
    info="#0284C7",
    info_soft="rgba(14,165,233,26)",
    code_bg="#F6F8FA",
    current_line="#EEF4FA",
    hover="#F0F2F5",
    selection="rgba(14,165,233,22)",
    shadow="rgba(15,23,42,18)",
)

DARK = Palette(
    bg="#17191D",
    surface="#1F2227",
    surface_alt="#24272D",
    border="#2E323A",
    border_strong="#3D434E",
    text="#F3F4F6",
    text_secondary="#A9B0BC",
    text_tertiary="#7C8492",
    accent="#38BDF8",
    accent_soft="rgba(56,189,248,30)",
    success="#34D399",
    success_soft="rgba(52,211,153,30)",
    warning="#FBBF24",
    warning_soft="rgba(251,191,36,34)",
    danger="#F87171",
    danger_soft="rgba(248,113,113,30)",
    info="#38BDF8",
    info_soft="rgba(56,189,248,30)",
    code_bg="#16181C",
    current_line="#1F2937",
    hover="#262A31",
    selection="rgba(56,189,248,30)",
    shadow="rgba(0,0,0,60)",
)


def palette() -> Palette:
    return DARK if isDarkTheme() else LIGHT


# --- Layer 2: typography / spacing / radii --------------------------------
FONT_UI = "Microsoft YaHei UI"
FONT_MONO = "Cascadia Mono, Consolas, Microsoft YaHei UI"

FS_DISPLAY = 28
FS_TITLE = 20
FS_SUBTITLE = 15
FS_BODY = 13
FS_CAPTION = 12
FS_MICRO = 11

SPACE_XS = 4
SPACE_SM = 8
SPACE_MD = 12
SPACE_LG = 16
SPACE_XL = 24
SPACE_2XL = 32

RADIUS_SM = 6
RADIUS_MD = 8
RADIUS_LG = 12


# --- Layer 3: status colour mapping ---------------------------------------
STATUS_COLORS: dict[str, tuple[str, str, str]] = {
    # key: (label, foreground token, soft background token)
    "accepted": ("已通过", "success", "success_soft"),
    "not_full": ("未满分", "warning", "warning_soft"),
    "not_accepted": ("未通过", "danger", "danger_soft"),
    "unattempted": ("未做", "text_tertiary", "surface_alt"),
    "wrong_book": ("错题", "danger", "danger_soft"),
    "starred": ("已收藏", "accent", "accent_soft"),
    "neutral": ("", "text_secondary", "surface_alt"),
}


def status_style(kind: str) -> tuple[str, str, str]:
    """Return (label, fg, bg) for a problem state using the active palette."""
    pal = palette()
    label, fg_name, bg_name = STATUS_COLORS.get(kind, STATUS_COLORS["unattempted"])
    return label, getattr(pal, fg_name), getattr(pal, bg_name)

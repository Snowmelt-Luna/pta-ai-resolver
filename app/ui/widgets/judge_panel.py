"""Judge panel: shows local verification / PTA judge status, case table and failing output."""

from __future__ import annotations

from dataclasses import dataclass, field

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.ui.theme.tokens import (
    FONT_MONO,
    FONT_UI,
    RADIUS_MD,
    SPACE_MD,
    SPACE_SM,
    SPACE_XS,
    palette,
)
from app.ui.widgets.components import FlatButton


@dataclass
class CaseRow:
    name: str
    status: str           # "AC" / "WA" / "RE" / "TLE" / "MLE" / "SECURITY" / "PENDING"
    elapsed_ms: float = 0.0
    expected: str = ""
    actual: str = ""
    stderr: str = ""


@dataclass
class JudgeState:
    kind: str = "idle"    # idle / local / submitted / judging / done / error
    title: str = ""
    detail: str = ""
    status: str = ""      # PTA status e.g. ACCEPTED / WRONG_ANSWER
    score: float | None = None
    total: float | None = None
    cases: list[CaseRow] = field(default_factory=list)
    failing: list[CaseRow] = field(default_factory=list)


# status -> (label, palette token)
_STATUS_TEXT: dict[str, tuple[str, str]] = {
    "AC": ("通过", "success"),
    "ACCEPTED": ("通过", "success"),
    "WA": ("答案错误", "danger"),
    "WRONG_ANSWER": ("答案错误", "danger"),
    "RE": ("运行错误", "danger"),
    "RUNTIME_ERROR": ("运行错误", "danger"),
    "TLE": ("超时", "warning"),
    "TIME_LIMIT_EXCEEDED": ("超时", "warning"),
    "MLE": ("内存超限", "warning"),
    "MEMORY_LIMIT_EXCEEDED": ("内存超限", "warning"),
    "SECURITY": ("安全拦截", "danger"),
    "COMPILE_ERROR": ("编译错误", "danger"),
    "PARTIAL_SOLVED": ("部分得分", "warning"),
    "PRESENTATION_ERROR": ("格式错误", "danger"),
    "OUTPUT_LIMIT_EXCEEDED": ("输出超限", "warning"),
    "NON_ZERO_EXIT_CODE": ("非零退出", "danger"),
    "PENDING": ("判题中", "accent"),
    "SUBMITTED": ("已提交", "accent"),
    "SAVED": ("已保存", "accent"),
    "UNVERIFIED": ("未验证", "warning"),
    "SAMPLE_FAILED": ("样例未通过", "danger"),
    "GENERATED": ("已生成", "accent"),
}


def status_meta(status: str) -> tuple[str, str]:
    return _STATUS_TEXT.get((status or "").upper(), (status or "未知", "text_tertiary"))


def _color(token: str) -> str:
    pal = palette()
    return getattr(pal, token, pal.text_secondary)


def _bg(token: str) -> str:
    pal = palette()
    return getattr(pal, f"{token}_soft", pal.surface_alt)


class _CaseLine(QFrame):
    def __init__(self, row: CaseRow, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.row = row
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, SPACE_SM, 0, SPACE_SM)
        layout.setSpacing(4)

        head = QHBoxLayout()
        head.setSpacing(SPACE_SM)
        self.name_label = QLabel(row.name, self)
        self.name_label.setFont(QFont(FONT_UI, 9))
        self.state_label = QLabel(status_meta(row.status)[0], self)
        self.state_label.setFont(QFont(FONT_UI, 8, QFont.Weight.DemiBold))
        self.time_label = QLabel(f"{row.elapsed_ms:.0f} ms" if row.elapsed_ms else "", self)
        self.time_label.setFont(QFont(FONT_MONO, 8))
        head.addWidget(self.name_label, 1)
        head.addWidget(self.state_label)
        head.addWidget(self.time_label)
        layout.addLayout(head)

        self.diff_label: QLabel | None = None
        if row.status not in ("AC", "ACCEPTED") and (row.expected or row.actual or row.stderr):
            self.diff_label = QLabel(self._diff_text(row), self)
            self.diff_label.setFont(QFont(FONT_MONO, 8))
            self.diff_label.setWordWrap(True)
            self.diff_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(self.diff_label)
        self.apply_theme()

    @staticmethod
    def _diff_text(row: CaseRow) -> str:
        parts = []
        if row.expected:
            parts.append(f"期望  {row.expected.strip()[:160]}")
        if row.actual:
            parts.append(f"实际  {row.actual.strip()[:160]}")
        if row.stderr:
            parts.append(f"错误  {row.stderr.strip()[:160]}")
        return "\n".join(parts)

    def apply_theme(self) -> None:
        pal = palette()
        _label, token = status_meta(self.row.status)
        self.setStyleSheet(f"QFrame {{ background: transparent; border: none; }}")
        self.name_label.setStyleSheet(f"color: {pal.text_secondary}; background: transparent;")
        self.state_label.setStyleSheet(
            f"color: {_color(token)}; background: transparent; font-weight: 600;"
        )
        self.time_label.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")
        if self.diff_label is not None:
            self.diff_label.setStyleSheet(
                f"color: {pal.text_secondary}; background: {pal.code_bg}; padding: 6px 8px; "
                f"border-radius: 6px; font-family: {FONT_MONO};"
            )


class JudgePanel(QWidget):
    """Right-hand lower panel showing verification & judge feedback."""

    repair_requested = pyqtSignal()
    submit_requested = pyqtSignal()
    verify_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = JudgeState()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_SM)

        self.banner = QFrame(self)
        self.banner.setObjectName("judgeBanner")
        self.banner.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        banner_layout = QVBoxLayout(self.banner)
        banner_layout.setContentsMargins(SPACE_MD, SPACE_SM, SPACE_MD, SPACE_SM)
        banner_layout.setSpacing(2)
        self.title_label = QLabel("尚未验证", self.banner)
        self.title_label.setFont(QFont(FONT_UI, 10, QFont.Weight.DemiBold))
        self.detail_label = QLabel("解题后会自动在本地沙箱跑题面样例", self.banner)
        self.detail_label.setFont(QFont(FONT_UI, 8))
        self.detail_label.setWordWrap(True)
        banner_layout.addWidget(self.title_label)
        banner_layout.addWidget(self.detail_label)
        layout.addWidget(self.banner)

        self.cases_box = QWidget(self)
        self.cases_container = QVBoxLayout(self.cases_box)
        self.cases_container.setContentsMargins(0, 0, 0, 0)
        self.cases_container.setSpacing(0)
        layout.addWidget(self.cases_box)
        layout.addStretch(1)

        actions = QHBoxLayout()
        actions.setSpacing(SPACE_SM)
        self.verify_button = FlatButton("本地验证", "secondary", parent=self)
        self.verify_button.clicked.connect(self.verify_requested.emit)
        self.repair_button = FlatButton("回灌修复", "secondary", parent=self)
        self.repair_button.clicked.connect(self.repair_requested.emit)
        self.submit_button = FlatButton("提交到 PTA", "primary", parent=self)
        self.submit_button.clicked.connect(self.submit_requested.emit)
        actions.addWidget(self.verify_button)
        actions.addStretch(1)
        actions.addWidget(self.repair_button)
        actions.addWidget(self.submit_button)
        layout.addLayout(actions)
        self.apply_theme()

    def set_state(self, state: JudgeState) -> None:
        self._state = state
        self.title_label.setText(state.title or "尚未验证")
        self.detail_label.setText(state.detail or "")
        self.detail_label.setVisible(bool(state.detail))

        while self.cases_container.count():
            item = self.cases_container.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

        for row in list(state.failing) + [c for c in state.cases if c not in state.failing][:12]:
            self.cases_container.addWidget(_CaseLine(row, self.cases_box))

        has_code = state.kind != "idle"
        self.verify_button.setEnabled(has_code)
        self.submit_button.setEnabled(has_code)
        self.repair_button.setVisible(bool(state.failing))
        if state.kind == "done" and state.status == "ACCEPTED":
            self.submit_button.setText("再次提交")
        else:
            self.submit_button.setText("提交到 PTA")
        self.apply_theme()

    def apply_theme(self) -> None:
        pal = palette()
        state = self._state
        if state.kind == "idle":
            fg, bg = pal.text_secondary, pal.surface_alt
        elif state.kind == "error":
            fg, bg = pal.danger, pal.danger_soft
        else:
            _label, token = status_meta(state.status)
            fg, bg = _color(token), _bg(token)
        self.banner.setStyleSheet(
            f"QFrame#judgeBanner {{ background: {bg}; border: none; border-radius: {RADIUS_MD}px; }}"
        )
        self.title_label.setStyleSheet(f"color: {fg}; background: transparent;")
        self.detail_label.setStyleSheet(f"color: {pal.text_secondary}; background: transparent;")
        for line in self.findChildren(_CaseLine):
            line.apply_theme()

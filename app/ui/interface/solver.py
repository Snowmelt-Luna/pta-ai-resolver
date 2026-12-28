"""题库工作台：三栏（题目列表 / 题面 / 代码与判题）+ 批量队列条。"""

from __future__ import annotations

import json
import math
import sqlite3

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QKeySequence, QPainter, QPen, QPolygonF, QShortcut
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSplitter,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import ComboBox, LineEdit

from app.core.events import bus
from app.core.pta.client import ProblemStore
from app.core.pta.compilers import (
    DEFAULT_COMPILER,
    normalize,
    pick_default,
    sort_codes,
)
from app.core.pta.compilers import label as compiler_label
from app.core.pta.custom_samples import (
    clear_accepted_drafts,
    draft_problem_ids,
    load_custom_samples,
    save_custom_sample,
)
from app.core.pta.models import CompileResult, JudgeCase, JudgeResult, Problem, ProblemSet
from app.core.pta.runner import _TERMINAL_FAILURES, DebugOutcome, PtaRunner
from app.core.pta.sync import FILTERS, filter_problems, load_progress
from app.core.solver.loop import SolveResult
from app.core.tasks import run_async
from app.infra.config import Settings
from app.infra.db import connect, get_kv, set_kv
from app.infra.logger import logger
from app.ui.theme.theme_manager import theme_signals
from app.ui.theme.tokens import FONT_MONO, RADIUS_LG, RADIUS_MD, palette, scrollbar_qss
from app.ui.widgets.code_editor import CodeEditor
from app.ui.widgets.components import (
    Card,
    ElideLabel,
    EmptyState,
    FilterChip,
    FlatButton,
    PageScroll,
    ProgressBar,
    clear_layout,
    refresh_children,
    style_label,
)
from app.ui.widgets.flow_layout import FlowLayout
from app.ui.widgets.judge_panel import (
    JudgePanel,
    JudgeView,
    view_from_debug,
    view_from_judge,
    view_from_solve,
)
from app.ui.widgets.message_box import MessageBox
from app.ui.widgets.statement_view import StatementView
from app.ui.widgets.toast import toast

_STATUS_TITLE = {
    "ACCEPTED": ("ok", "已通过", "Accepted"),
    "WRONG_ANSWER": ("bad", "未通过", "答案错误"),
    "COMPILE_ERROR": ("bad", "未通过", "编译错误"),
    "RUNTIME_ERROR": ("bad", "未通过", "运行错误"),
    "TIME_LIMIT_EXCEEDED": ("bad", "未通过", "超时"),
    "MEMORY_LIMIT_EXCEEDED": ("bad", "未通过", "内存超限"),
    "PARTIAL_ACCEPTED": ("warn", "部分得分", "部分通过"),
    "PRESENTATION_ERROR": ("warn", "未通过", "格式错误"),
}


# --------------------------------------------------------------------- glyphs
class _GlyphButton(QWidget):
    """Small custom-painted checkbox / star (crisp at any DPI)."""

    clicked = pyqtSignal()

    def __init__(self, kind: str, active: bool, size: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._kind = kind
        self._active = active
        self._hover = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_active(self, active: bool) -> None:
        self._active = active
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        pal = palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        width, height = float(self.width()), float(self.height())
        if self._kind == "check":
            rect = QRectF(1.0, 1.0, width - 2.0, height - 2.0)
            if self._active:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(pal.accent))
                painter.drawRoundedRect(rect, 4, 4)
                pen = QPen(QColor(pal.on_accent), 1.7)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.drawLine(QPointF(4.2, 8.4), QPointF(6.9, 11.0))
                painter.drawLine(QPointF(6.9, 11.0), QPointF(11.7, 5.2))
            else:
                pen = QPen(QColor(pal.text_secondary if self._hover else pal.border_strong), 1.4)
                painter.setPen(pen)
                painter.setBrush(QColor(pal.surface))
                painter.drawRoundedRect(rect, 4, 4)
        else:  # star
            color = pal.warning if self._active else (pal.text_tertiary if self._hover else pal.border_strong)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            cx, cy, outer = width / 2.0, height / 2.0 + 0.5, width / 2.0 - 0.5
            inner = outer * 0.44
            points = []
            for i in range(10):
                radius = outer if i % 2 == 0 else inner
                angle = -math.pi / 2 + i * math.pi / 5
                points.append(QPointF(cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
            painter.drawPolygon(QPolygonF(points))
        painter.end()


class ProblemRow(QWidget):
    clicked = pyqtSignal(str)
    toggled = pyqtSignal(str, bool)
    star_toggled = pyqtSignal(str)

    def __init__(self, problem: Problem, selected: bool = False, checked: bool = False,
                 has_draft: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.problem = problem
        self._selected = selected
        self._checked = checked
        self._hover = False
        self.setFixedHeight(56)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 6, 0)
        layout.setSpacing(8)

        self.checkbox = _GlyphButton("check", checked, 16, self)
        self.checkbox.clicked.connect(self._on_check)

        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(1)
        line1 = QHBoxLayout()
        line1.setContentsMargins(0, 0, 0, 0)
        line1.setSpacing(6)
        self.label_label = QLabel(problem.label or "", self)
        self.title_label = ElideLabel(problem.title or problem.id, self)
        line1.addWidget(self.label_label)
        line1.addWidget(self.title_label, 1)
        self.meta_label = QLabel("", self)
        texts.addStretch(1)
        texts.addLayout(line1)
        texts.addWidget(self.meta_label)
        texts.addStretch(1)

        self.score_label = QLabel(f"{problem.score:g}" if problem.score else "", self)
        self.draft_label = QLabel("稿", self)
        self.draft_label.setToolTip("有本地代码草稿")
        self.draft_label.setVisible(has_draft)
        self.star = _GlyphButton("star", bool(problem.starred), 18, self)
        self.star.clicked.connect(lambda: self.star_toggled.emit(self.problem.id))

        layout.addWidget(self.checkbox)
        layout.addLayout(texts, 1)
        layout.addWidget(self.draft_label)
        layout.addWidget(self.score_label)
        layout.addWidget(self.star)
        self.apply_theme()

    # -------------------------------------------------------------- state
    def set_selected(self, value: bool) -> None:
        if value != self._selected:
            self._selected = value
            self.apply_theme()

    def set_checked(self, value: bool) -> None:
        self._checked = value
        self.checkbox.set_active(value)

    def set_starred(self, value: bool) -> None:
        self.problem.starred = value
        self.star.set_active(value)

    def set_draft(self, value: bool) -> None:
        self.draft_label.setVisible(value)

    def _on_check(self) -> None:
        self._checked = not self._checked
        self.checkbox.set_active(self._checked)
        self.toggled.emit(self.problem.id, self._checked)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self.problem.id)
        super().mouseReleaseEvent(event)

    # -------------------------------------------------------------- paint
    def paintEvent(self, _event) -> None:  # noqa: N802
        pal = palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect())
        if self._selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(pal.accent_soft))
            painter.drawRoundedRect(rect, 8, 8)
            painter.setBrush(QColor(pal.accent))
            painter.drawRoundedRect(QRectF(0.0, 10.0, 3.0, rect.height() - 20.0), 1.5, 1.5)
        elif self._hover:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(pal.hover))
            painter.drawRoundedRect(rect, 8, 8)
        painter.end()

    def apply_theme(self) -> None:
        pal = palette()
        style_label(
            self.label_label, color=pal.accent if self._selected else pal.text_secondary,
            size=12, weight=700, mono=True,
        )
        style_label(self.title_label, color=pal.text, size=13, weight=600)
        style_label(self.score_label, color=pal.text_secondary, size=12)
        style_label(self.draft_label, color=pal.accent, size=10, weight=700)
        status_map = {
            "PROBLEM_ACCEPTED": ("已通过", pal.success),
            "PROBLEM_WRONG_ANSWER": ("未通过", pal.danger),
        }
        text, color = status_map.get(self.problem.problem_status, ("未作答", pal.text_tertiary))
        score_part = (
            f'<span style="color:{pal.text_secondary};"> · {self.problem.score:g} 分</span>'
            if self.problem.score else ""
        )
        self.meta_label.setStyleSheet(
            f"background: transparent; font-size: 11px; color: {pal.text_secondary};"
        )
        self.meta_label.setText(f'<span style="color:{color};">{text}</span>{score_part}')
        self.checkbox.update()
        self.star.update()
        self.update()


# --------------------------------------------------------------- stdin dialog
class StdinDialog(QDialog):
    def __init__(self, problem: Problem, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._problem = problem
        self._custom = load_custom_samples(problem.id)
        self.setWindowTitle("在线调试")
        self.resize(540, 480)
        pal = palette()
        self.setStyleSheet(f"QDialog {{ background: {pal.surface}; }}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        title = QLabel(f"在线调试 · {problem.label} {problem.title}".strip(), self)
        style_label(title, color=pal.text, size=14, weight=700)
        hint = QLabel(
            "输入会作为标准输入传给程序，在 PTA 评测机上运行；不计分、不写入提交记录。", self
        )
        style_label(hint, color=pal.text_secondary, size=12, wrap=True)
        layout.addWidget(title)
        layout.addWidget(hint)

        sample_row = QHBoxLayout()
        sample_row.setSpacing(6)
        sample_label = QLabel("使用样例：", self)
        style_label(sample_label, color=pal.text_tertiary, size=12)
        sample_row.addWidget(sample_label)
        for index, sample in enumerate(problem.samples[:4]):
            button = FlatButton(f"样例 {index + 1}", "secondary", self, small=True)
            button.clicked.connect(
                lambda _=False, s=sample: self._apply_sample(s.input, s.output)
            )
            sample_row.addWidget(button)
        for index, sample in enumerate(self._custom[:4]):
            button = FlatButton(f"自定义 {index + 1}", "secondary", self, small=True)
            button.clicked.connect(
                lambda _=False, s=sample: self._apply_sample(s.input, s.output)
            )
            sample_row.addWidget(button)
        if not problem.samples and not self._custom:
            no_sample = QLabel("本题无样例，可手动输入并保存为自定义样例", self)
            style_label(no_sample, color=pal.warning, size=12)
            sample_row.addWidget(no_sample)
        sample_row.addStretch(1)
        layout.addLayout(sample_row)

        self.editor = QPlainTextEdit(self)
        self.editor.setFont(self._mono_font())
        self.editor.setStyleSheet(
            f"QPlainTextEdit {{ background: {pal.code_bg}; color: {pal.text}; "
            f"border: 1px solid {pal.code_border}; border-radius: {RADIUS_MD}px; padding: 8px; }}"
            + scrollbar_qss()
        )
        self.editor.setPlaceholderText("输入（stdin）")
        layout.addWidget(self.editor, 1)

        expected_row = QHBoxLayout()
        expected_row.setSpacing(8)
        expected_label = QLabel("期望输出：", self)
        style_label(expected_label, color=pal.text_tertiary, size=12)
        self.expected_edit = QLineEdit(self)
        self.expected_edit.setPlaceholderText("可选，用于与实际输出对比")
        self.expected_edit.setStyleSheet(
            f"QLineEdit {{ background: {pal.code_bg}; color: {pal.text}; "
            f"border: 1px solid {pal.code_border}; border-radius: {RADIUS_MD}px; padding: 6px 8px; }}"
        )
        save_sample = FlatButton("保存为样例", "ghost", self, small=True)
        save_sample.clicked.connect(self._save_sample)
        expected_row.addWidget(expected_label)
        expected_row.addWidget(self.expected_edit, 1)
        expected_row.addWidget(save_sample)
        layout.addLayout(expected_row)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        cancel = FlatButton("取消", "secondary", self)
        cancel.clicked.connect(self.reject)
        run = FlatButton("运行", "primary", self)
        run.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(run)
        layout.addLayout(buttons)

        first = problem.samples[0] if problem.samples else (self._custom[0] if self._custom else None)
        if first is not None:
            self._apply_sample(first.input, first.output)

    def _apply_sample(self, stdin: str, expected: str) -> None:
        self.editor.setPlainText(stdin)
        self.expected_edit.setText(expected.strip())

    def _save_sample(self) -> None:
        stdin = self.editor.toPlainText().rstrip("\n")
        if not stdin.strip():
            self._toast_info("请输入内容", "标准输入不能为空")
            return
        save_custom_sample(self._problem.id, stdin, self.expected_edit.text().rstrip("\n"))
        self._custom = load_custom_samples(self._problem.id)
        self._toast_success("已保存样例", "后续「解题」与「在线调试」会自动包含该用例")

    @staticmethod
    def _mono_font():
        from PyQt6.QtGui import QFont

        return QFont(FONT_MONO, 10)

    def input_text(self) -> str:
        return self.editor.toPlainText()

    def expected_text(self) -> str:
        text = self.expected_edit.text().strip()
        if text:
            return text
        stdin = self.editor.toPlainText().strip()
        for sample in list(self._problem.samples) + list(load_custom_samples(self._problem.id)):
            if sample.input.strip() == stdin:
                return sample.output.strip()
        return ""

    def _toast(self, kind: str, title: str, content: str) -> None:
        from app.ui.widgets.toast import toast

        toast(self, kind, title, content)

    def _toast_success(self, title: str, content: str) -> None:
        self._toast("success", title, content)

    def _toast_info(self, title: str, content: str) -> None:
        self._toast("info", title, content)


# ------------------------------------------------------------------ the page
class SolverPage(QWidget):
    def __init__(self, settings: Settings, coordinator, runner: PtaRunner, client,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.coordinator = coordinator
        self.runner = runner
        self.client = client

        self._sets: list[ProblemSet] = []
        self._problems: list[Problem] = []
        self._visible: list[Problem] = []
        self._rows: dict[str, ProblemRow] = {}
        self._checked: set[str] = set()
        self._current: Problem | None = None
        self._codes: dict[str, str] = {}
        self._judge: dict[str, JudgeView] = {}
        self._compiler_codes: list[str] = [DEFAULT_COMPILER]
        self._compiler: str = self.settings.solver.default_compiler or DEFAULT_COMPILER
        self._filter: str = "all"
        self._keyword: str = ""
        self._rendered_key: tuple[str, str] | None = None
        self._async_ops = 0
        self._draft_ids: set[str] = draft_problem_ids()
        self._last_successful: list[str] = []

        self._draft_timer = QTimer(self)
        self._draft_timer.setSingleShot(True)
        self._draft_timer.setInterval(600)
        self._draft_timer.timeout.connect(self._flush_draft)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self._after_filter_changed)
        self._progress_timer = QTimer(self)
        self._progress_timer.setSingleShot(True)
        self._progress_timer.setInterval(250)
        self._progress_timer.timeout.connect(self._do_progress_changed)

        self._build_ui()
        self._wire()
        self._apply_theme()
        self.reload_sets()

    # --------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---------------- top bar
        self.top = QWidget(self)
        self.top.setObjectName("solverTop")
        self.top.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        tv = QVBoxLayout(self.top)
        tv.setContentsMargins(24, 16, 24, 12)
        tv.setSpacing(10)

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        self.page_title = QLabel("题库", self.top)
        self.set_combo = ComboBox(self.top)
        self.set_combo.setFixedHeight(34)
        self.set_combo.setFixedWidth(250)
        self.set_combo.currentIndexChanged.connect(self._on_set_changed)
        self.search_edit = LineEdit(self.top)
        self.search_edit.setPlaceholderText("搜索题号或标题")
        self.search_edit.setFixedHeight(34)
        self.search_edit.setFixedWidth(210)
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._on_search)
        self.refresh_button = FlatButton("更新题库", "secondary", self.top)
        self.refresh_button.setToolTip("从 PTA 重新拉取全部题目（完整同步）")
        self.refresh_button.clicked.connect(self._refresh)
        self.drafts_button = FlatButton("草稿", "ghost", self.top)
        self.drafts_button.clicked.connect(self._open_drafts_menu)
        row1.addWidget(self.page_title)
        row1.addWidget(self.set_combo)
        row1.addStretch(1)
        row1.addWidget(self.search_edit)
        row1.addWidget(self.drafts_button)
        row1.addWidget(self.refresh_button)
        tv.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(10)
        self.progress_bar = ProgressBar(height=6)
        self.progress_bar.setMaximumWidth(420)
        self.progress_text = QLabel("", self.top)
        self.sync_hint = QLabel("", self.top)
        row2.addWidget(self.progress_bar, 1)
        row2.addWidget(self.progress_text)
        row2.addStretch(1)
        row2.addWidget(self.sync_hint)
        tv.addLayout(row2)
        outer.addWidget(self.top)

        # ---------------- panes
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setHandleWidth(1)
        self.splitter.setChildrenCollapsible(False)
        outer.addWidget(self.splitter, 1)

        # left: filters + list + batch bar
        self.left = QWidget(self)
        self.left.setMinimumWidth(258)
        lv = QVBoxLayout(self.left)
        lv.setContentsMargins(20, 12, 10, 10)
        lv.setSpacing(0)
        self.chips_widget = QWidget(self.left)
        self.chip_flow = FlowLayout(self.chips_widget, spacing=6)
        self.chips: list[FilterChip] = []
        for key, text in FILTERS:
            chip = FilterChip(text, key, self.chips_widget)
            chip.setChecked(key == "all")
            chip.clicked.connect(lambda _=False, k=key: self._on_filter(k))
            self.chip_flow.addWidget(chip)
            self.chips.append(chip)
        lv.addWidget(self.chips_widget)
        lv.addSpacing(6)
        self.select_bar = QWidget(self.left)
        select_layout = QHBoxLayout(self.select_bar)
        select_layout.setContentsMargins(2, 0, 2, 0)
        select_layout.setSpacing(6)
        self.select_all_button = FlatButton("全选", "ghost", self.select_bar, small=True)
        self.select_none_button = FlatButton("取消全选", "ghost", self.select_bar, small=True)
        self.select_summary = QLabel("已选 0 / 可见 0", self.select_bar)
        self.select_all_button.clicked.connect(self._select_all_visible)
        self.select_none_button.clicked.connect(self._clear_checked)
        select_layout.addWidget(self.select_all_button)
        select_layout.addWidget(self.select_none_button)
        select_layout.addStretch(1)
        select_layout.addWidget(self.select_summary)
        lv.addWidget(self.select_bar)
        lv.addSpacing(6)

        self.list_scroll = PageScroll(self.left, margins=(0, 0, 4, 0), spacing=2)
        self.list_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_body = self.list_scroll.body
        self.list_body.addStretch(1)
        lv.addWidget(self.list_scroll, 1)

        self.batch_bar = QFrame(self.left)
        self.batch_bar.setObjectName("batchBar")
        self.batch_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bl = QHBoxLayout(self.batch_bar)
        bl.setContentsMargins(10, 7, 8, 7)
        bl.setSpacing(8)
        self.batch_selected = QLabel("已选 0 题", self.batch_bar)
        self.batch_solve = FlatButton("解题选中", "primary", self.batch_bar, small=True)
        self.batch_submit = FlatButton("提交选中", "secondary", self.batch_bar, small=True)
        self.batch_clear = FlatButton("清除", "ghost", self.batch_bar, small=True)
        self.batch_solve.clicked.connect(self._solve)
        self.batch_submit.clicked.connect(lambda: self._batch_submit())
        self.batch_clear.clicked.connect(self._clear_checked)
        bl.addWidget(self.batch_selected)
        bl.addStretch(1)
        bl.addWidget(self.batch_solve)
        bl.addWidget(self.batch_submit)
        bl.addWidget(self.batch_clear)
        lv.addSpacing(8)
        lv.addWidget(self.batch_bar)
        self.batch_bar.setVisible(False)

        # middle: statement
        self.mid = QWidget(self)
        mv = QVBoxLayout(self.mid)
        mv.setContentsMargins(14, 14, 14, 14)
        mv.setSpacing(0)
        self.statement = StatementView(self.mid)
        mv.addWidget(self.statement)

        # right: compiler + editor + actions + judge
        self.right = QWidget(self)
        self.right.setMinimumWidth(380)
        rv = QVBoxLayout(self.right)
        rv.setContentsMargins(12, 14, 20, 10)
        rv.setSpacing(9)

        tool = QHBoxLayout()
        tool.setSpacing(8)
        self.compiler_combo = ComboBox(self.right)
        self.compiler_combo.setFixedHeight(34)
        self.compiler_combo.setMinimumWidth(180)
        self.compiler_combo.setMaximumWidth(220)
        self.compiler_combo.currentIndexChanged.connect(self._on_compiler_changed)
        self.solve_button = FlatButton("解题", "primary", self.right)
        self.solve_button.setFixedWidth(88)
        self.solve_button.clicked.connect(self._solve)
        tool.addWidget(self.compiler_combo)
        tool.addStretch(1)
        tool.addWidget(self.solve_button)
        rv.addLayout(tool)

        self.editor_card = Card(self.right, padding=0, radius=RADIUS_LG)
        self.editor = CodeEditor(self.editor_card)
        self.editor.textChanged.connect(self._on_editor_changed)
        self.editor_card.body.addWidget(self.editor)
        rv.addWidget(self.editor_card, 100)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.debug_button = FlatButton("在线调试", "secondary", self.right)
        self.submit_button = FlatButton("提交到 PTA", "primary", self.right)
        self.clear_button = FlatButton("清空", "ghost", self.right, small=True)
        self.debug_button.clicked.connect(self._debug)
        self.submit_button.clicked.connect(self._submit)
        self.clear_button.clicked.connect(self._clear_code)
        actions.addWidget(self.debug_button)
        actions.addWidget(self.submit_button)
        actions.addStretch(1)
        actions.addWidget(self.clear_button)
        rv.addLayout(actions)

        self.judge_panel = JudgePanel(self.right)
        rv.addWidget(self.judge_panel, 113)

        self.splitter.addWidget(self.left)
        self.splitter.addWidget(self.mid)
        self.splitter.addWidget(self.right)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 55)
        self.splitter.setStretchFactor(2, 45)
        self.splitter.setSizes([296, 470, 500])

        # ---------------- queue bar
        self.queue_wrap = QWidget(self)
        qw = QVBoxLayout(self.queue_wrap)
        qw.setContentsMargins(20, 0, 20, 10)
        qw.setSpacing(0)
        self.queue_bar = QFrame(self.queue_wrap)
        self.queue_bar.setObjectName("queueBar")
        self.queue_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.queue_bar.setFixedHeight(40)
        ql = QHBoxLayout(self.queue_bar)
        ql.setContentsMargins(12, 0, 10, 0)
        ql.setSpacing(12)
        self.queue_text = QLabel("运行中 0 / 0", self.queue_bar)
        self.queue_prog = ProgressBar(height=6)
        self.queue_prog.setFixedWidth(96)
        self.queue_items = QLabel("", self.queue_bar)
        self.queue_items.setTextFormat(Qt.TextFormat.RichText)
        self.submit_success_button = FlatButton("提交本次成功", "secondary", self.queue_bar, small=True)
        self.submit_success_button.clicked.connect(lambda: self._batch_submit(self._last_successful))
        self.submit_success_button.setVisible(False)
        self.cancel_all_button = FlatButton("取消全部", "ghost", self.queue_bar, small=True)
        self.cancel_all_button.clicked.connect(self._on_cancel_all)
        ql.addWidget(self.queue_text)
        ql.addWidget(self.queue_prog)
        ql.addWidget(self.queue_items, 1)
        ql.addWidget(self.submit_success_button)
        ql.addWidget(self.cancel_all_button)
        qw.addWidget(self.queue_bar)
        outer.addWidget(self.queue_wrap)
        self.queue_wrap.setVisible(False)

    # ------------------------------------------------------------------ wiring
    def _wire(self) -> None:
        self.coordinator.task_done.connect(self._on_task_done)
        self.coordinator.batch_done.connect(self._on_batch_done)
        self.coordinator.queue.changed.connect(self._refresh_queue_bar)
        self.judge_panel.repair_requested.connect(self._repair_from_feedback)
        self.splitter.splitterMoved.connect(lambda *_args: self._sync_chip_height())
        bus.problem_sets_loaded.connect(lambda _sets: self.reload_sets())
        bus.progress_changed.connect(self._on_progress_changed)
        bus.session_changed.connect(lambda _ok: self.reload_sets())
        bus.session_changed.connect(lambda _ok: self._update_actions())
        theme_signals.changed.connect(self._apply_theme)
        self._install_shortcuts()

    def _install_shortcuts(self) -> None:
        from PyQt6.QtCore import Qt as _Qt

        bindings = (
            ("Ctrl+K", self._focus_search),
            ("Ctrl+Return", self._submit),
            ("Ctrl+D", self._debug),
            ("Ctrl+S", self._flush_draft),
            ("Alt+Down", lambda: self._step_problem(1)),
            ("Alt+Up", lambda: self._step_problem(-1)),
            ("Esc", self._hide_queue_if_idle),
        )
        for sequence, callback in bindings:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(_Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)

    def _focus_search(self) -> None:
        if not self.isVisible():
            return
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def _step_problem(self, delta: int) -> None:
        if not self.isVisible() or not self._visible or self._current is None:
            return
        ids = [p.id for p in self._visible]
        if self._current.id not in ids:
            return
        index = (ids.index(self._current.id) + delta) % len(ids)
        self._select_problem(ids[index])

    def _open_drafts_menu(self) -> None:
        from PyQt6.QtWidgets import QMenu

        self._draft_ids = draft_problem_ids()
        menu = QMenu(self)
        menu.addAction(f"只看有草稿（{len(self._draft_ids)} 题）", lambda: self._on_filter("drafts"))
        menu.addSeparator()
        menu.addAction("清理已通过题草稿", self._on_clear_accepted_drafts)
        menu.exec(self.drafts_button.mapToGlobal(
            self.drafts_button.rect().bottomLeft()
        ))

    def _on_clear_accepted_drafts(self) -> None:
        if not MessageBox.confirm(
            self, "清理已通过题草稿",
            "将删除已在 PTA 通过的题目的本地代码草稿，未通过与未作答题目不受影响。",
            confirm_text="清理草稿", cancel_text="取消",
        ):
            return
        removed = clear_accepted_drafts()
        self._draft_ids = draft_problem_ids()
        self._after_filter_changed()
        self._toast_success("已清理草稿", f"清理了 {removed} 份已通过题草稿")

    # ------------------------------------------------------------------- theme
    def _apply_theme(self) -> None:
        pal = palette()
        self.top.setStyleSheet(
            f"QWidget#solverTop {{ background: {pal.bg}; border: none; }}"
        )
        self.splitter.setStyleSheet(f"QSplitter::handle {{ background: {pal.border}; }}")
        self.batch_bar.setStyleSheet(
            f"QFrame#batchBar {{ background: {pal.accent_soft}; border: 1px solid {pal.accent}; "
            "border-radius: 8px; }"
        )
        self.queue_bar.setStyleSheet(
            f"QFrame#queueBar {{ background: {pal.accent_soft}; border: 1px solid {pal.accent}; "
            "border-radius: 10px; }"
        )
        style_label(self.page_title, color=pal.text, size=20, weight=700)
        style_label(self.progress_text, color=pal.text_secondary, size=12)
        style_label(self.sync_hint, color=pal.text_tertiary, size=11)
        style_label(self.batch_selected, color=pal.accent, size=12, weight=600)
        style_label(self.select_summary, color=pal.text_tertiary, size=11)
        style_label(self.queue_text, color=pal.accent, size=12, weight=600)
        style_label(self.queue_items, color=pal.text_secondary, size=12)
        refresh_children(self)
        self.statement.apply_theme()
        if self._current is not None and self._rendered_key is not None:
            self.statement.show_problem(self._current, self._current.status_text)
        for row in self._rows.values():
            row.apply_theme()

    # ------------------------------------------------------------------- sets
    def _current_set_id(self) -> str:
        return str(self.set_combo.currentData() or "")

    def _current_set(self) -> ProblemSet | None:
        sid = self._current_set_id()
        return next((item for item in self._sets if item.id == sid), None)

    def _exam_id(self) -> str:
        item = self._current_set()
        return item.exam_id if item and item.exam_id else ""

    def reload_sets(self) -> None:
        self._sets = ProblemStore.load_problem_sets()
        current = self._current_set_id()
        ordered = sorted(
            self._sets,
            key=lambda item: 0 if item.status == "PROCESSING" else 1,
        )
        self._sets = ordered
        self.set_combo.blockSignals(True)
        self.set_combo.clear()
        for item in ordered:
            self.set_combo.addItem(item.title or item.id, userData=item.id)
        saved = get_kv("last_set")
        target = current if any(item.id == current for item in ordered) else (
            saved if any(item.id == saved for item in ordered) else (ordered[0].id if ordered else "")
        )
        if target:
            index = self.set_combo.findData(target)
            if index >= 0:
                self.set_combo.setCurrentIndex(index)
        self.set_combo.blockSignals(False)
        if target:
            self._load_set(target, keep=(target == current))
        else:
            self._show_no_data()

    def _show_no_data(self) -> None:
        self._problems = []
        self._visible = []
        clear_layout(self.list_body)
        self._rows.clear()
        empty = EmptyState(
            "还没有题目集",
            "登录 PTA 并同步后，你的课程、作业与考试题目集会出现在这里。",
            "立即同步题库",
            self.list_body.parentWidget(),
            icon="sync",
            tone="accent",
            action=self._refresh,
        )
        self.list_body.addWidget(empty)
        empty.show()
        self.list_body.addStretch(1)
        self.statement.show_message(
            "还没有可学习的题目",
            "先登录并同步 PTA 题库，再回来开始解题。",
            icon="layers",
        )
        self.judge_panel.set_view(JudgeView())
        self._update_header()
        self._update_actions()

    def _on_set_changed(self, _index: int = 0) -> None:
        sid = self._current_set_id()
        if sid:
            self._load_set(sid)

    def _load_set(self, set_id: str, keep: bool = False) -> None:
        self._flush_before_switch()
        set_kv("last_set", set_id)
        self._problems = ProblemStore.load_problems(set_id)
        if not keep:
            self._checked.clear()
        self._load_compilers()
        self._apply_filter()
        self._update_header()
        current_id = self._current.id if self._current else ""
        if keep and current_id and any(p.id == current_id for p in self._visible):
            self._current = next(p for p in self._problems if p.id == current_id)
            self._select_problem(current_id, force=True)
            return
        if not self._problems:
            self._current = None
            self._rendered_key = None
            self.statement.show_message(
                "该题目集还没有缓存题目",
                "点击右上角「更新题库」，从 PTA 拉取题目列表与做题状态。",
                icon="layers",
                action_text="刷新题目",
                on_action=self._refresh,
            )
            self.judge_panel.set_view(JudgeView())
            self._update_actions()
            return
        if self._visible:
            target = self._default_problem() or self._visible[0]
            self._current = None
            self._select_problem(target.id, force=True)
        else:
            self._current = None
            self._rendered_key = None
            self.statement.show_message(
                "没有符合条件的题目",
                "换个筛选条件，或清空搜索关键词后再试。",
                icon="search",
                action_text="清空筛选条件",
                on_action=self._reset_filters,
            )
            self.judge_panel.set_view(JudgeView())
            self._update_actions()

    def _default_problem(self) -> Problem | None:
        sid = self._current_set_id()
        remembered = get_kv(f"last_problem:{sid}") if sid else ""
        if remembered:
            hit = next((p for p in self._visible if p.id == remembered), None)
            if hit is not None and hit.problem_status != "PROBLEM_ACCEPTED":
                return hit
        for problem in self._visible:
            if problem.problem_status in ("PROBLEM_NO_ANSWER", "", "NO_PROBLEM_STATUS"):
                return problem
        for problem in self._visible:
            if problem.problem_status != "PROBLEM_ACCEPTED":
                return problem
        return self._visible[0] if self._visible else None

    def _load_compilers(self) -> None:
        item = self._current_set()
        codes = sort_codes(list(item.compilers)) if item and item.compilers else [DEFAULT_COMPILER]
        self._compiler_codes = codes
        self.compiler_combo.blockSignals(True)
        self.compiler_combo.clear()
        for code in codes:
            self.compiler_combo.addItem(compiler_label(code), userData=code)
        target = pick_default(codes, self._compiler or self.settings.solver.default_compiler)
        index = self.compiler_combo.findData(target)
        if index >= 0:
            self.compiler_combo.setCurrentIndex(index)
        self.compiler_combo.blockSignals(False)
        self._compiler = str(self.compiler_combo.currentData() or target)

    def _set_compiler(self, code: str) -> None:
        target = normalize(code)
        if target not in self._compiler_codes:
            if not target:
                return
            self._compiler_codes.append(target)
            self.compiler_combo.addItem(compiler_label(target), userData=target)
        index = self.compiler_combo.findData(target)
        if index >= 0:
            self.compiler_combo.blockSignals(True)
            self.compiler_combo.setCurrentIndex(index)
            self.compiler_combo.blockSignals(False)
            self._compiler = target

    def _on_compiler_changed(self, _index: int = 0) -> None:
        self._compiler = str(self.compiler_combo.currentData() or self._compiler)

    # ------------------------------------------------------------- filtering
    def _apply_filter(self) -> None:
        self._visible = filter_problems(
            self._problems, self._filter, self._keyword, draft_ids=self._draft_ids
        )
        self._rebuild_list()

    def _after_filter_changed(self) -> None:
        self._flush_before_switch()
        self._apply_filter()
        if not self._problems:
            return
        current_visible = self._current is not None and any(p.id == self._current.id for p in self._visible)
        if self._visible:
            if not current_visible:
                target = self._default_problem() or self._visible[0]
                self._select_problem(target.id, force=True)
            return
        self._current = None
        self._rendered_key = None
        self.statement.show_message(
            "没有符合条件的题目",
            "换个筛选条件，或清空搜索关键词后再试。",
            icon="search",
            action_text="清空筛选条件",
            on_action=self._reset_filters,
        )
        self.judge_panel.set_view(JudgeView())
        self._update_actions()

    def _rebuild_list(self) -> None:
        clear_layout(self.list_body)
        self._rows.clear()
        if not self._visible:
            empty = EmptyState(
                "没有匹配的题目",
                "当前筛选条件下没有题目，换个筛选或清空搜索关键词再试。",
                "清空筛选",
                self.list_body.parentWidget(),
                icon="search",
                compact=True,
                action=self._reset_filters,
            )
            self.list_body.addWidget(empty)
            empty.show()
        current_id = self._current.id if self._current else ""
        for problem in self._visible:
            row = ProblemRow(
                problem, selected=problem.id == current_id, checked=problem.id in self._checked,
                has_draft=problem.id in self._draft_ids,
            )
            row.clicked.connect(self._select_problem)
            row.toggled.connect(self._on_row_toggled)
            row.star_toggled.connect(self._on_star_toggled)
            self.list_body.addWidget(row)
            row.show()
            self._rows[problem.id] = row
        self.list_body.addStretch(1)
        self._sync_chip_height()
        self._update_selection_bar()

    def _sync_chip_height(self) -> None:
        width = self.chips_widget.width() or 262
        height = self.chip_flow.heightForWidth(width)
        if height > 0 and self.chips_widget.height() != height:
            self.chips_widget.setFixedHeight(height)
        self.chips_widget.updateGeometry()

    def _on_filter(self, key: str) -> None:
        self._filter = key
        for chip in self.chips:
            chip.blockSignals(True)
            chip.setChecked(chip.key == key)
            chip.blockSignals(False)
            chip.apply_theme()
        self._after_filter_changed()

    def _on_search(self, text: str) -> None:
        self._keyword = (text or "").strip()
        self._search_timer.start()

    def _reset_filters(self) -> None:
        self._filter = "all"
        self._keyword = ""
        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)
        for chip in self.chips:
            chip.blockSignals(True)
            chip.setChecked(chip.key == "all")
            chip.blockSignals(False)
            chip.apply_theme()
        self._after_filter_changed()

    def _on_row_toggled(self, problem_id: str, checked: bool) -> None:
        if checked:
            self._checked.add(problem_id)
        else:
            self._checked.discard(problem_id)
        self._update_selection_bar()

    def _clear_checked(self) -> None:
        self._checked.clear()
        for row in self._rows.values():
            row.set_checked(False)
        self._update_selection_bar()

    def _on_star_toggled(self, problem_id: str) -> None:
        new_value = ProblemStore.toggle_star(problem_id)
        problem = next((p for p in self._problems if p.id == problem_id), None)
        if problem is not None:
            problem.starred = new_value
        row = self._rows.get(problem_id)
        if row is not None:
            row.set_starred(new_value)
        if self._filter == "starred":
            self._after_filter_changed()

    def _select_all_visible(self) -> None:
        self._checked.update(problem.id for problem in self._visible)
        for row in self._rows.values():
            row.set_checked(row.problem.id in self._checked)
        self._update_selection_bar()

    def _update_selection_bar(self) -> None:
        count = len(self._checked)
        visible = len(self._visible)
        visible_selected = sum(1 for problem in self._visible if problem.id in self._checked)
        self.batch_bar.setVisible(count > 0)
        self.batch_selected.setText(f"已选 {count} 题")
        self.select_summary.setText(f"已选 {count} / 可见 {visible}")
        self.select_all_button.setEnabled(bool(self._visible) and visible_selected < visible)
        self.select_none_button.setEnabled(count > 0)
        self._update_actions()

    # --------------------------------------------------------------- header UI
    def _update_header(self) -> None:
        pal = palette()
        sid = self._current_set_id()
        progress = load_progress(sid) if sid else None
        if progress and progress.total:
            self.progress_bar.set_value(progress.percent)
            self.progress_bar.set_color(pal.success if progress.is_complete else None)
            self.progress_text.setText(
                f"已通过 {progress.accepted}/{progress.total} · 未通过 {progress.wrong} · "
                f"未作答 {progress.unanswered}（{int(progress.percent * 100)}%）"
            )
        else:
            self.progress_bar.set_value(0)
            self.progress_text.setText("尚无题目缓存，点击「刷新」同步" if not self._problems else "")
        item = self._current_set()
        if item is not None and not item.can_submit:
            self.sync_hint.setText("该题目集已结束或不可提交，仅可浏览题面")
        else:
            self.sync_hint.setText("")
        self.progress_bar.update()

    # ----------------------------------------------------------- problem select
    def open_set(self, set_id: str, problem_id: str = "") -> None:
        if not self._sets:
            self.reload_sets()
        index = self.set_combo.findData(set_id)
        if index >= 0 and self._current_set_id() != set_id:
            self.set_combo.blockSignals(True)
            self.set_combo.setCurrentIndex(index)
            self.set_combo.blockSignals(False)
            self._load_set(set_id)
        if problem_id:
            self._select_problem(problem_id, force=True)

    def _select_problem(self, problem_id: str, force: bool = False) -> None:
        problem = next((p for p in self._problems if p.id == problem_id), None)
        if problem is None:
            return
        if not force and self._current is not None and self._current.id == problem_id:
            return
        self._flush_before_switch()
        self._current = problem
        self._draft_timer.stop()
        sid = self._current_set_id()
        if sid:
            set_kv(f"last_problem:{sid}", problem_id)
        for other_id, row in self._rows.items():
            row.set_selected(other_id == problem_id)
        required_compiler = normalize(problem.compiler)
        if required_compiler:
            self._set_compiler(required_compiler)
        self.compiler_combo.setEnabled(not bool(required_compiler))
        self.compiler_combo.setToolTip(
            f"该题指定使用 {compiler_label(required_compiler)}，语言已锁定" if required_compiler else ""
        )
        self.statement.show_problem(problem, problem.status_text)
        self._rendered_key = (problem.id, problem.problem_status)

        code = self._codes.get(problem_id)
        if code is None:
            code, draft_compiler = self._load_draft(problem_id)
            if draft_compiler and not required_compiler:
                self._set_compiler(draft_compiler)
            self._codes[problem_id] = code
        self.editor.blockSignals(True)
        self.editor.setPlainText(code or "")
        self.editor.blockSignals(False)
        self.editor.verticalScrollBar().setValue(0)

        view = self._judge.get(problem_id)
        if view is None:
            view = self._view_from_latest(problem) or JudgeView()
            self._judge[problem_id] = view
        self.judge_panel.set_view(view)
        row = self._rows.get(problem_id)
        if row is not None:
            self.list_scroll.ensureWidgetVisible(row, 0, 28)
        self._update_actions()

    def _view_from_latest(self, problem: Problem) -> JudgeView | None:
        with connect() as conn:
            row = conn.execute(
                "SELECT status, score, compiler, time_sec, memory_bytes, detail_json FROM submissions "
                "WHERE problem_set_problem_id=? ORDER BY submitted_at DESC, rowid DESC LIMIT 1",
                (problem.id,),
            ).fetchone()
        if row is None:
            return None
        status = str(row["status"] or "")
        try:
            detail = json.loads(row["detail_json"] or "{}")
        except ValueError:
            detail = {}
        if isinstance(detail, dict) and (detail.get("cases") or detail.get("compile")):
            compile_raw = detail.get("compile") if isinstance(detail.get("compile"), dict) else {}
            compile_result = CompileResult(
                **{k: compile_raw[k] for k in ("success", "log", "error") if k in compile_raw}
            )
            cases = [JudgeCase(**c) for c in detail.get("cases") or [] if isinstance(c, dict)]
            public = detail.get("public_cases") if isinstance(detail.get("public_cases"), dict) else {}
            result = JudgeResult(
                status=status, score=row["score"], compiler=str(row["compiler"] or ""),
                time_sec=float(row["time_sec"] or 0), memory_bytes=int(row["memory_bytes"] or 0),
                compile=compile_result, cases=cases,
                public_cases={str(k): bool(v) for k, v in public.items()},
            )
            return view_from_judge(result, problem.score or None)
        kind, pill, title = _STATUS_TITLE.get(
            status.upper(), ("neutral", status or "已提交", status or "已提交")
        )
        meta = f"{row['score']:g} 分" if row["score"] is not None else ""
        return JudgeView(
            kind=kind, pill=pill, title=title, meta=meta,
            detail="来自官方判题记录（暂无详细用例）",
        )

    # ------------------------------------------------------------------- drafts
    def _load_draft(self, problem_id: str) -> tuple[str, str]:
        try:
            with connect() as conn:
                row = conn.execute(
                    "SELECT code, compiler FROM drafts WHERE problem_id=?", (problem_id,)
                ).fetchone()
        except sqlite3.Error:
            return "", ""
        if row is None:
            return "", ""
        return str(row["code"] or ""), str(row["compiler"] or "")

    def _save_draft(self, problem_id: str, code: str, *, compiler: str | None = None,
                    refresh_filter: bool = True) -> None:
        draft_compiler = normalize(compiler) or self._compiler
        try:
            with connect() as conn:
                conn.execute(
                    "INSERT INTO drafts (problem_id, code, compiler, updated_at) "
                    "VALUES (?, ?, ?, datetime('now')) "
                    "ON CONFLICT(problem_id) DO UPDATE SET code=excluded.code, "
                    "compiler=excluded.compiler, updated_at=datetime('now')",
                    (problem_id, code, draft_compiler),
                )
        except sqlite3.Error as exc:
            logger.debug("保存草稿失败: %s", exc)
            return
        if code.strip():
            self._draft_ids.add(problem_id)
        else:
            self._draft_ids.discard(problem_id)
        row = self._rows.get(problem_id)
        if row is not None:
            row.set_draft(problem_id in self._draft_ids)
        if refresh_filter and self._filter == "drafts":
            self._after_filter_changed()

    def _on_editor_changed(self) -> None:
        if self._current is not None:
            self._codes[self._current.id] = self.editor.toPlainText()
        self._draft_timer.start()
        self._update_actions()

    def _flush_draft(self, apply_filter: bool = True) -> None:
        self._draft_timer.stop()
        if self._current is None:
            return
        code = self.editor.toPlainText()
        self._codes[self._current.id] = code
        self._save_draft(self._current.id, code, refresh_filter=False)
        if apply_filter and self._filter == "drafts":
            self._after_filter_changed()

    def _flush_before_switch(self) -> None:
        """Persist a pending debounce write before changing the active problem/set."""
        if not self._draft_timer.isActive() or self._current is None:
            return
        self._draft_timer.stop()
        code = self.editor.toPlainText()
        self._codes[self._current.id] = code
        self._save_draft(self._current.id, code, refresh_filter=False)

    def flush_pending_draft(self) -> None:
        """Called by the main window on shutdown so the last edit is not lost."""
        if self._current is not None:
            self._flush_draft(apply_filter=False)

    def _resolved_compiler(self, problem: Problem | None) -> str:
        """A problem-level compiler is authoritative; otherwise use the dropdown."""
        if problem is not None and problem.compiler:
            required = normalize(problem.compiler)
            if required:
                return required
        return normalize(self._compiler) or DEFAULT_COMPILER

    def _is_logged_in(self) -> bool:
        session = getattr(self.window(), "session", None)
        if session is None:
            return True
        return bool(getattr(session, "cookie_records", None))

    def _is_busy(self) -> bool:
        queue = getattr(self.coordinator, "queue", None)
        active = queue.active() if queue is not None and hasattr(queue, "active") else False
        return bool(active) or self._async_ops > 0

    # ---------------------------------------------------------------- actions
    def _update_actions(self) -> None:
        problem = self._current
        has_code = bool(self.editor.toPlainText().strip())
        item = self._current_set()
        exam_id = self._exam_id()
        logged_in = self._is_logged_in()
        can_submit = bool(logged_in and item and item.can_submit and exam_id)
        can_solve = can_submit
        busy = self._is_busy()
        checked = len(self._checked)
        self.solve_button.setText(f"解题 {checked} 题" if checked else "解题")
        self.solve_button.setFixedWidth(96 if checked else 88)
        self.solve_button.setEnabled(bool(problem or checked) and can_solve and not busy)
        self.debug_button.setEnabled(bool(problem and has_code and can_submit and not busy))
        self.submit_button.setEnabled(bool(problem and has_code and can_submit and not busy))
        self.clear_button.setEnabled(bool(has_code) and not busy)
        self.batch_solve.setEnabled(bool(checked) and can_solve and not busy)
        self.batch_submit.setEnabled(bool(checked) and can_submit and not busy)
        self.submit_success_button.setEnabled(bool(logged_in) and not busy)

    def _begin_op(self) -> None:
        self._async_ops += 1
        self._update_actions()

    def _end_op(self) -> None:
        self._async_ops = max(0, self._async_ops - 1)
        self._update_actions()

    # ------------------------------------------------------------------ solve
    def _solve(self) -> None:
        if self._is_busy():
            return
        if not self._is_logged_in():
            self._toast_warning("尚未登录", "请先完成 PTA 登录，在线调试验证需要有效会话")
            return
        exam_id = self._exam_id()
        selected_set = self._current_set()
        if not exam_id or selected_set is None or not selected_set.can_submit:
            self._toast_warning("当前题目集不可解题", "题目集已结束或缺少考试 ID，请刷新后重试")
            return
        if self._checked:
            targets = [p for p in self._problems if p.id in self._checked]
        elif self._current is not None:
            targets = [self._current]
        else:
            targets = []
        if not targets:
            return
        if len(targets) == 1:
            compiler = self._resolved_compiler(targets[0])
            running_view = JudgeView(
                kind="running", pill="解题中",
                title="正在生成代码并在 PTA 在线调试…",
                detail="完成（或失败）后结果会自动显示在这里",
            )
            self._judge[targets[0].id] = running_view
            self.judge_panel.set_view(running_view)
            self.coordinator.solve_one(exam_id, targets[0], compiler)
        else:
            compiler = self._compiler
            self.coordinator.solve_batch(exam_id, targets, compiler, None)
            self._toast_info("开始批量解题", f"共 {len(targets)} 题，可在底部队列条查看进度")
        self._update_actions()

    def _short_title(self, problem_id: str) -> str:
        problem = next((p for p in self._problems if p.id == problem_id), None)
        title = problem.title if problem is not None else problem_id
        return (title or "")[:18]

    def _on_task_done(self, result: SolveResult) -> None:
        problem_id = result.problem_id
        view = view_from_solve(result)
        self._judge[problem_id] = view
        if result.code:
            self._codes[problem_id] = result.code
            self._save_draft(problem_id, result.code, compiler=result.compiler)
        if self._current is not None and self._current.id == problem_id:
            if result.code:
                self.editor.blockSignals(True)
                self.editor.setPlainText(result.code)
                self.editor.blockSignals(False)
                self.editor.verticalScrollBar().setValue(0)
            self.judge_panel.set_view(view)
        if result.ok:
            bus.status_changed.emit(f"「{self._short_title(problem_id)}」样例全部通过")
        else:
            bus.status_changed.emit(f"「{self._short_title(problem_id)}」{result.detail or '未通过'}")
        self._update_actions()

    def _on_batch_done(self, results: list[SolveResult]) -> None:
        ok = sum(1 for item in results if item.ok)
        self._last_successful = [
            item.problem_id for item in results
            if item.ok and item.code and item.status in ("AC", "UNVERIFIED", "GENERATED")
        ]
        submitted = any(
            item.status in ("ACCEPTED", "AC_SUBMITTED", "OBJECTIVE_SAVED") for item in results
        )
        unverified = results and all(item.status == "UNVERIFIED" for item in results)
        if len(results) > 1:
            status_text = f"批量解题完成：{ok}/{len(results)} 成功"
            bus.status_changed.emit(status_text)
            if unverified:
                self._toast_warning("题面无样例", f"{len(results)} 题均未做在线验证，请手动调试或添加自定义样例")
            else:
                hint = "已自动提交到 PTA" if submitted else "样例验证通过，尚未提交；可点「提交本次成功」"
                self._toast_success("批量解题完成", f"{ok}/{len(results)} 题通过 · {hint}")
        elif results:
            if results[0].ok:
                bus.status_changed.emit(f"解题完成 · {results[0].status}")
            else:
                bus.status_changed.emit("解题完成 · 未通过样例")
        self._refresh_queue_bar()
        self._update_actions()

    # ----------------------------------------------------------------- submit
    def _submit(self) -> None:
        if not self.isVisible() and self.parentWidget() is not None:
            return
        if self._is_busy():
            return
        problem, exam_id = self._current, self._exam_id()
        code = self.editor.toPlainText().strip()
        if problem is None or not exam_id or not code:
            return
        selected_set = self._current_set()
        if not self._is_logged_in() or selected_set is None or not selected_set.can_submit:
            self._toast_warning("当前题目集不可提交", "请确认已登录 PTA 且题目集尚未结束")
            return
        if problem.problem_status == "PROBLEM_ACCEPTED" and not MessageBox.confirm(
            self, "重新提交已通过题目",
            f"{problem.label} {problem.title} 已通过，重新提交会新增一条判题记录。仍要继续吗？",
            confirm_text="重新提交", cancel_text="取消",
        ):
            return
        self._flush_draft()
        compiler = self._resolved_compiler(problem)
        self._begin_op()
        running_view = JudgeView(
            kind="running", pill="判题中", title="正在提交到 PTA…",
            detail="约 1–2 秒后返回判题结果",
        )
        self._judge[problem.id] = running_view
        self.judge_panel.set_view(running_view)

        def job():
            return self.runner.submit(exam_id, problem, code, compiler)

        run_async(
            job,
            on_done=lambda outcome: self._on_submit_done(problem, outcome),
            on_error=self._on_async_error,
        )

    def _on_submit_done(self, problem: Problem, outcome) -> None:
        self._end_op()
        if isinstance(outcome, tuple) and len(outcome) == 2:
            submission_id, judged = outcome
        else:
            submission_id, judged = "", None
        if judged is None:
            view = JudgeView(
                kind="warn", pill="判题中", title="已提交，判题结果尚未返回",
                detail=f"submission {submission_id}，可稍后在记录页查看",
            )
        else:
            view = view_from_judge(judged, problem.score or None)
        self._judge[problem.id] = view
        if self._current is not None and self._current.id == problem.id:
            self.judge_panel.set_view(view)
        if judged is not None:
            accepted = (judged.status or "").upper() == "ACCEPTED"
            new_status = "PROBLEM_ACCEPTED" if accepted else "PROBLEM_WRONG_ANSWER"
            ProblemStore.set_status(problem.id, new_status)
            problem.problem_status = new_status
            bus.progress_changed.emit()
            if accepted:
                self._toast_success("已通过", f"{problem.label} {problem.title}".strip())
            else:
                self._toast_warning("未通过", f"{problem.label} {problem.title}".strip() + f" · {view.title}")
            bus.status_changed.emit(f"判题结果：{view.title}")
        self._update_actions()

    # ---------------------------------------------------------- batch submit
    def _batch_submit(self, target_ids: list[str] | None = None) -> None:
        self.flush_pending_draft()
        if self._is_busy():
            return
        if not self._is_logged_in():
            self._toast_warning("尚未登录", "请先完成 PTA 登录再提交")
            return
        exam_id = self._exam_id()
        selected_set = self._current_set()
        if not exam_id or selected_set is None or not selected_set.can_submit:
            self._toast_warning("当前题目集不可提交", "请确认题目集尚未结束且考试 ID 已同步")
            return
        ids = list(target_ids if target_ids is not None else self._checked)
        if not ids:
            return
        items: list[tuple[Problem, str, str]] = []
        for pid in ids:
            problem = next((p for p in self._problems if p.id == pid), None)
            if problem is None:
                continue
            code = self._codes.get(pid, "")
            if not code.strip():
                code, _draft_compiler = self._load_draft(pid)
            if code.strip():
                compiler = normalize(problem.compiler) or self._compiler
                items.append((problem, code, compiler))
        if not items:
            self._toast_warning("没有可提交的代码", "请先解题或在这些题目中编写代码")
            return
        already_accepted = [problem for problem, _code, _compiler in items
                            if problem.problem_status == "PROBLEM_ACCEPTED"]
        if already_accepted and not MessageBox.confirm(
            self, "包含已通过题目",
            f"本次提交中有 {len(already_accepted)} 道题已通过，继续会为它们新增判题记录。",
            confirm_text="仍然提交", cancel_text="取消",
        ):
            return
        self._begin_op()

        def job():
            outcomes = []
            for problem, code, compiler in items:
                try:
                    sid, judged = self.runner.submit(exam_id, problem, code, compiler)
                    outcomes.append((problem, sid, judged))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("批量提交失败 problem=%s: %s", problem.id, exc)
                    outcomes.append((problem, "", None))
            return outcomes

        run_async(
            job,
            on_done=self._on_batch_submit_done,
            on_error=self._on_async_error,
        )
        self._toast_info("开始批量提交", f"共 {len(items)} 题，按 PTA 限频逐题提交")

    def _on_batch_submit_done(self, outcomes: list[tuple]) -> None:
        self._end_op()
        accepted = 0
        for problem, _sid, judged in outcomes:
            if judged is None:
                continue
            status = (judged.status or "").upper()
            view = view_from_judge(judged, problem.score or None)
            self._judge[problem.id] = view
            if status == "ACCEPTED":
                accepted += 1
                new_status = "PROBLEM_ACCEPTED"
            elif status in _TERMINAL_FAILURES:
                new_status = "PROBLEM_WRONG_ANSWER"
            else:
                # JUDGING / timed-out results must not overwrite the platform status.
                new_status = problem.problem_status
            if new_status != problem.problem_status:
                ProblemStore.set_status(problem.id, new_status)
                problem.problem_status = new_status
            if self._current is not None and self._current.id == problem.id:
                self.judge_panel.set_view(view)
        bus.progress_changed.emit()
        if accepted:
            self._toast_success("批量提交完成", f"{accepted}/{len(outcomes)} 题通过 PTA 全部评测")
        else:
            self._toast_warning("批量提交完成", f"提交了 {len(outcomes)} 题，可在记录页查看详细判题")

    # ---------------------------------------------------------- feedback repair
    def _repair_from_feedback(self, feedback: str) -> None:
        problem, exam_id = self._current, self._exam_id()
        if problem is None or not exam_id or not feedback.strip():
            return
        if self.coordinator.queue.active():
            self._toast_warning("队列忙", "请等待当前批次结束后再修复")
            return
        code = self.editor.toPlainText()
        running_view = JudgeView(
            kind="running", pill="修复中",
            title="正在根据失败反馈修复代码…",
            detail="生成后仍会在 PTA 在线调试验证",
        )
        self._judge[problem.id] = running_view
        self.judge_panel.set_view(running_view)
        self.coordinator.repair_one(
            exam_id, problem, code, [feedback[:1600]], self._compiler
        )
        self._toast_info("开始反馈修复", f"已把 {len(feedback.splitlines())} 行失败信息回灌模型")

    # ------------------------------------------------------------------ debug
    def _debug(self) -> None:
        if not self.isVisible() and self.parentWidget() is not None:
            return
        if self._is_busy():
            return
        problem, exam_id = self._current, self._exam_id()
        code = self.editor.toPlainText().strip()
        if problem is None or not exam_id or not code:
            return
        selected_set = self._current_set()
        if not self._is_logged_in() or selected_set is None or not selected_set.can_submit:
            self._toast_warning("当前题目集不可调试", "请确认已登录 PTA 且题目集尚未结束")
            return
        dialog = StdinDialog(problem, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        test_input = dialog.input_text()
        expected = dialog.expected_text()
        compiler = self._resolved_compiler(problem)
        self._begin_op()
        running_view = JudgeView(
            kind="running", pill="调试中", title="正在 PTA 在线调试…",
            detail="不计分，不影响提交记录",
        )
        self._judge[problem.id] = running_view
        self.judge_panel.set_view(running_view)

        def job():
            return self.runner.debug(exam_id, problem, code, test_input, compiler, expected)

        run_async(
            job,
            on_done=lambda outcome: self._on_debug_done(problem, test_input, expected, outcome),
            on_error=self._on_async_error,
        )

    def _on_debug_done(self, problem: Problem, test_input: str, expected: str,
                       outcome: DebugOutcome) -> None:
        self._end_op()
        view = view_from_debug(outcome, test_input, expected)
        self._judge[problem.id] = view
        if self._current is not None and self._current.id == problem.id:
            self.judge_panel.set_view(view)
        bus.status_changed.emit(f"在线调试：{view.title}")

    def _on_async_error(self, message: str) -> None:
        self._end_op()
        self.judge_panel.set_view(JudgeView(
            kind="bad", pill="失败", title="操作失败", detail=message,
        ))
        self._toast_warning("操作失败", message)
        bus.status_changed.emit("操作失败")

    def _clear_code(self) -> None:
        code = self.editor.toPlainText().strip()
        if code and not MessageBox.confirm(
            self,
            "清空当前代码",
            "编辑器中的代码将被清空，且无法撤销。题目草稿也会同步清空。",
            confirm_text="清空代码",
            cancel_text="取消",
            danger=True,
        ):
            return
        self.editor.setPlainText("")
        self._draft_timer.stop()
        if self._current is not None:
            self._codes[self._current.id] = ""
            self._save_draft(self._current.id, "")
        self.editor.setFocus()
        self._update_actions()

    def _on_cancel_all(self) -> None:
        queue = self.coordinator.queue
        active = queue.active()
        total = len(queue.entries())
        if active:
            if not MessageBox.confirm(
                self,
                "取消全部任务",
                f"当前有 {total} 道题正在排队或解题中，取消后将立即停止后续任务。",
                confirm_text="取消全部",
                cancel_text="继续运行",
                danger=True,
            ):
                return
        self.coordinator.cancel_all()

    # ------------------------------------------------------------- queue bar
    def _refresh_queue_bar(self) -> None:
        pal = palette()
        queue = self.coordinator.queue
        entries = queue.entries()
        if not entries:
            self.queue_wrap.setVisible(False)
            self._update_actions()
            return
        finished, total, _running = queue.counts()
        active = queue.active()
        self.queue_text.setText(
            f"运行中 {finished} / {total}" if active else f"已完成 {finished} / {total}"
        )
        self.queue_prog.set_value(finished / total if total else 0)
        labels = {p.id: (p.label or p.title[:5]) for p in self._problems}
        parts: list[str] = []
        colors = {
            "done": pal.success, "failed": pal.danger, "running": pal.accent,
            "queued": pal.text_tertiary, "cancelled": pal.text_tertiary,
        }
        marks = {"done": "√", "failed": "×", "running": "●", "queued": "○", "cancelled": "–"}
        for entry in entries[:8]:
            tag = labels.get(entry.problem_id) or (entry.title or entry.problem_id)[:5]
            color = colors.get(entry.state, pal.text_tertiary)
            parts.append(
                f'<span style="color:{color};"><b>{tag}</b> {marks.get(entry.state, "○")}</span>'
            )
        self.queue_items.setText("&nbsp;&nbsp;&nbsp;".join(parts))
        self.submit_success_button.setVisible(
            not active and bool(self._last_successful)
        )
        self.queue_wrap.setVisible(True)
        if not active:
            QTimer.singleShot(6000, self._hide_queue_if_idle)
        self._update_actions()

    def _hide_queue_if_idle(self) -> None:
        if not self.coordinator.queue.active():
            self.queue_wrap.setVisible(False)

    # ------------------------------------------------------------ refresh data
    def _refresh(self) -> None:
        window = self.window()
        session = getattr(window, "session", None)
        cookies = getattr(session, "cookie_records", None)
        if session is not None and not cookies:
            login = getattr(window, "_start_login", None)
            if callable(login):
                login()
            self._toast_info("需要登录", "请在弹出的登录窗口完成 PTA 登录后自动同步")
            return
        starter = getattr(window, "start_sync", None)
        if callable(starter):
            starter("full")
            self._toast_info("开始同步", "正在从 PTA 拉取题目集、题目与状态")

    # ------------------------------------------------------------------ progress
    def _on_progress_changed(self) -> None:
        # Multiple workers can finish within milliseconds; coalesce UI rebuilds.
        self._progress_timer.start()

    def _do_progress_changed(self) -> None:
        sid = self._current_set_id()
        if not sid:
            return
        keep_id = self._current.id if self._current else ""
        self._problems = ProblemStore.load_problems(sid)
        self._apply_filter()
        self._update_header()
        if keep_id:
            problem = next((p for p in self._problems if p.id == keep_id), None)
            still_visible = bool(self._visible) and any(p.id == keep_id for p in self._visible)
            if problem is not None and still_visible:
                self._current = problem
                for pid, row in self._rows.items():
                    row.set_selected(pid == keep_id)
                key = (problem.id, problem.problem_status)
                if self._rendered_key != key:
                    self.statement.show_problem(problem, problem.status_text)
                    self._rendered_key = key
            else:
                self._after_filter_changed()
        self._update_actions()

    # ------------------------------------------------------------------ toasts
    def _toast(self, kind: str, title: str, content: str) -> None:
        toast(self, kind, title, content)

    def _toast_success(self, title: str, content: str) -> None:
        self._toast("success", title, content)

    def _toast_warning(self, title: str, content: str) -> None:
        self._toast("warning", title, content)

    def _toast_info(self, title: str, content: str) -> None:
        self._toast("info", title, content)

    # ---------------------------------------------------------------- resize
    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._sync_chip_height()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        # The initial selection happens before the page has a real size, so the
        # list could not scroll to it yet; do it once the page is actually shown.
        QTimer.singleShot(0, self._ensure_current_visible)

    def _ensure_current_visible(self) -> None:
        if self._current is None:
            return
        row = self._rows.get(self._current.id)
        if row is not None and self._visible:
            self.list_scroll.ensureWidgetVisible(row, 0, 28)

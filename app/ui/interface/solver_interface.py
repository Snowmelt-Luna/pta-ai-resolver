"""题库工作台：左侧题目列表、中间题面、右侧代码与判题面板，底部批量队列。"""

from __future__ import annotations

import json

from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from qfluentwidgets import ComboBox, InfoBar, SearchLineEdit, TextBrowser

from app.core.coordinator import TaskCoordinator
from app.core.events import bus
from app.core.feedback_loop import FeedbackLoop, RepairOutcome
from app.core.pta.client import PtaClient
from app.core.pta.models import OBJECTIVE_TYPES, Problem, Sample
from app.core.pta.progress import progress_for
from app.core.pta.status import (
    FILTER_LABELS,
    ProblemInfo,
    classify,
    filter_problems,
    load_problem_info_map,
)
from app.core.pta.submitter import SubmitOutcome, Submitter
from app.core.solver.loop import SolveResult
from app.infra.config import Settings
from app.infra.db import connect
from app.ui.theme.theme_manager import theme_signals
from app.ui.theme.tokens import (
    FONT_UI,
    RADIUS_LG,
    RADIUS_MD,
    SPACE_LG,
    SPACE_MD,
    SPACE_SM,
    SPACE_XS,
    palette,
    status_style,
)
from app.ui.widgets.code_editor import CodeEditor
from app.ui.widgets.components import (
    Card,
    EmptyState,
    FilterChip,
    FlatButton,
    PageHeader,
    StatusPill,
    apply_page_surface,
)
from app.ui.widgets.flow_layout import FlowLayout
from app.ui.widgets.judge_panel import CaseRow, JudgePanel, JudgeState, status_meta
from app.ui.widgets.problem_row import ProblemRow
from app.ui.widgets.statement_renderer import render_statement


# --------------------------------------------------------------------------
# Background worker for submit / repair / verify / hand-in
# --------------------------------------------------------------------------
class _ActionSignals(QObject):
    done = pyqtSignal(object, object)


class _ActionWorker(QObject):
    def __init__(
        self,
        submitter: Submitter,
        feedback_loop: FeedbackLoop,
        mode: str,
        exam_id: str,
        problem: Problem | None = None,
        code: str = "",
        language: str = "PYTHON3",
        custom_samples: list[Sample] | None = None,
    ) -> None:
        super().__init__()
        self.submitter = submitter
        self.feedback_loop = feedback_loop
        self.mode = mode
        self.exam_id = exam_id
        self.problem = problem
        self.code = code
        self.language = language
        self.custom_samples = custom_samples or []
        self.signals = _ActionSignals()

    def run(self) -> None:
        try:
            if self.mode == "verify" and self.problem is not None:
                payload = self.feedback_loop.verify_code(
                    self.problem, self.code, self.language, self.custom_samples
                )
            elif self.mode == "submit_edited" and self.problem is not None:
                payload = self.feedback_loop.verify_and_submit_code(
                    self.exam_id, self.problem, self.code, self.language, self.custom_samples
                )
            elif self.mode == "repair" and self.problem is not None:
                payload = self.feedback_loop.repair_and_resubmit(
                    self.exam_id, self.problem, self.code,
                    language=self.language, custom_samples=self.custom_samples,
                )
            elif self.mode == "end":
                self.submitter.end_exam(self.exam_id, force_confirm=True)
                payload = {"ended": True}
            else:
                raise ValueError(f"未知操作: {self.mode}")
            self.signals.done.emit(payload, None)
        except Exception as exc:  # noqa: BLE001 - surface to UI
            self.signals.done.emit(None, str(exc))


# --------------------------------------------------------------------------
# Custom tests dialog
# --------------------------------------------------------------------------
class CustomTestsDialog(QDialog):
    def __init__(self, problem: Problem, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.problem = problem
        self.setWindowTitle(f"自定义测试用例 · {problem.title[:28]}")
        self.resize(640, 480)
        pal = palette()
        self.setStyleSheet(f"QDialog {{ background: {pal.bg}; }}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(SPACE_SM)

        title = QLabel("题面样例之外的额外本地验证用例", self)
        title.setFont(QFont(FONT_UI, 11, QFont.Weight.DemiBold))
        title.setStyleSheet(f"color: {pal.text};")
        layout.addWidget(title)

        self.rows_widget = QWidget(self)
        self.rows_layout = QVBoxLayout(self.rows_widget)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(4)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self.rows_widget)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        layout.addWidget(scroll, 1)

        form = QHBoxLayout()
        form.setSpacing(SPACE_SM)
        self.input_edit = TextBrowser(self)
        self.input_edit.setPlaceholderText("标准输入")
        self.output_edit = TextBrowser(self)
        self.output_edit.setPlaceholderText("期望输出")
        self.input_edit.setFixedHeight(90)
        self.output_edit.setFixedHeight(90)
        form.addWidget(self.input_edit, 1)
        form.addWidget(self.output_edit, 1)
        layout.addLayout(form)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.add_button = FlatButton("添加用例", "primary", parent=self)
        self.add_button.clicked.connect(self._add)
        self.close_button = FlatButton("完成", "secondary", parent=self)
        self.close_button.clicked.connect(self.accept)
        buttons.addWidget(self.add_button)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)
        self._refresh()

    def _refresh(self) -> None:
        while self.rows_layout.count():
            item = self.rows_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        rows = PtaClient.custom_test_rows(self.problem.id)
        if not rows:
            empty = QLabel("暂无自定义用例", self.rows_widget)
            empty.setStyleSheet(f"color: {palette().text_tertiary};")
            self.rows_layout.addWidget(empty)
            return
        for row in rows:
            line = QWidget(self.rows_widget)
            row_layout = QHBoxLayout(line)
            row_layout.setContentsMargins(0, 2, 0, 2)
            label = QLabel(
                f"#{row['id']}  输入 {row['input'].strip()[:36]!r} → 输出 {row['output'].strip()[:36]!r}",
                line,
            )
            label.setStyleSheet(f"color: {palette().text_secondary};")
            delete = FlatButton("删除", "ghost", parent=line)
            delete.setFixedWidth(56)
            delete.clicked.connect(lambda _c=False, rid=row["id"]: self._delete(rid))
            row_layout.addWidget(label, 1)
            row_layout.addWidget(delete)
            self.rows_layout.addWidget(line)

    def _add(self) -> None:
        inp = self.input_edit.toPlainText()
        out = self.output_edit.toPlainText()
        if not inp.strip():
            InfoBar.warning("输入为空", "请填写标准输入", parent=self)
            return
        PtaClient.add_custom_test(self.problem.id, inp, out)
        self.input_edit.clear()
        self.output_edit.clear()
        self._refresh()

    def _delete(self, test_id: int) -> None:
        PtaClient.delete_custom_test(test_id)
        self._refresh()


# --------------------------------------------------------------------------
# Queue drawer
# --------------------------------------------------------------------------
class _QueueEntryRow(QFrame):
    cancel_clicked = pyqtSignal(str)

    def __init__(self, problem_id: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.problem_id = problem_id
        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE_MD, 6, SPACE_SM, 6)
        layout.setSpacing(SPACE_SM)
        self.title_label = QLabel("", self)
        self.title_label.setFont(QFont(FONT_UI, 9))
        self.state_label = QLabel("排队中", self)
        self.state_label.setFont(QFont(FONT_UI, 8, QFont.Weight.DemiBold))
        self.cancel_button = FlatButton("取消", "ghost", parent=self)
        self.cancel_button.setFixedWidth(52)
        self.cancel_button.setFixedHeight(26)
        self.cancel_button.clicked.connect(lambda: self.cancel_clicked.emit(self.problem_id))
        layout.addWidget(self.title_label, 1)
        layout.addWidget(self.state_label)
        layout.addWidget(self.cancel_button)
        self.apply_theme("queued", "", "")

    def update_entry(self, title: str, state: str, status: str) -> None:
        self.title_label.setText(title[:34])
        text, token = status_meta(status) if status else ("", "")
        if state == "queued":
            text, token = "排队中", "text_tertiary"
        elif state == "running":
            text, token = "解题中…", "accent"
        elif state == "cancelled":
            text, token = "已取消", "text_tertiary"
        elif state == "done":
            text, token = text or "完成", "success"
        elif state == "failed":
            text, token = text or "失败", "danger"
        self.apply_theme(state, text, token)
        self.cancel_button.setVisible(state in ("queued", "running"))

    def apply_theme(self, state: str, text: str, token: str) -> None:
        pal = palette()
        self.setStyleSheet(f"QFrame {{ background: transparent; border: none; }}")
        self.title_label.setStyleSheet(f"color: {pal.text}; background: transparent;")
        color = pal.text_tertiary if token == "text_tertiary" else getattr(pal, token, pal.text_secondary)
        self.state_label.setText(text)
        self.state_label.setStyleSheet(f"color: {color}; background: transparent;")


class _QueueBar(QFrame):
    """Bottom strip: summary + expand/cancel all."""

    toggle_requested = pyqtSignal()
    cancel_all_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("queueBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE_MD, 0, SPACE_SM, 0)
        layout.setSpacing(SPACE_SM)
        self.summary_label = QLabel("", self)
        self.summary_label.setFont(QFont(FONT_UI, 9))
        self.detail_label = QLabel("", self)
        self.detail_label.setFont(QFont(FONT_UI, 8))
        self.toggle_button = FlatButton("展开队列", "ghost", parent=self)
        self.toggle_button.setFixedHeight(28)
        self.toggle_button.clicked.connect(self.toggle_requested.emit)
        self.cancel_button = FlatButton("全部取消", "ghost", parent=self)
        self.cancel_button.setFixedHeight(28)
        self.cancel_button.clicked.connect(self.cancel_all_requested.emit)
        layout.addWidget(self.summary_label)
        layout.addWidget(self.detail_label)
        layout.addStretch(1)
        layout.addWidget(self.toggle_button)
        layout.addWidget(self.cancel_button)
        self.setFixedHeight(40)
        self.apply_theme()

    def set_summary(self, summary: str, detail: str, active: bool, expanded: bool) -> None:
        self.summary_label.setText(summary)
        self.detail_label.setText(detail)
        self.toggle_button.setText("收起队列" if expanded else "展开队列")
        self.cancel_button.setEnabled(active)

    def apply_theme(self) -> None:
        pal = palette()
        self.setStyleSheet(
            f"QFrame#queueBar {{ background: {pal.surface}; border: 1px solid {pal.border}; "
            f"border-radius: {RADIUS_MD}px; }}"
        )
        self.summary_label.setStyleSheet(f"color: {pal.text}; background: transparent;")
        self.detail_label.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")


# --------------------------------------------------------------------------
# Main workbench
# --------------------------------------------------------------------------
class SolverInterface(QWidget):
    def __init__(
        self,
        settings: Settings,
        coordinator: TaskCoordinator,
        submitter: Submitter,
        feedback_loop: FeedbackLoop,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("solverInterface")
        self.settings = settings
        self.coordinator = coordinator
        self.submitter = submitter
        self.feedback_loop = feedback_loop

        self._problems: list[Problem] = []
        self._visible: list[Problem] = []
        self._rows: dict[str, ProblemRow] = {}
        self._checked: set[str] = set()
        self._info_map: dict[str, ProblemInfo] = {}
        self._results: dict[str, SolveResult] = {}
        self._judge: dict[str, JudgeState] = {}
        self._filter_key = "all"
        self._keyword = ""
        self._current: Problem | None = None
        self._queue_expanded = False
        self._queue_rows: dict[str, _QueueEntryRow] = {}
        self.exam_id = ""
        self._action_thread: QThread | None = None
        self._action_worker: _ActionWorker | None = None
        self._action_mode = ""

        self._build_ui()
        self._connect_signals()
        self._apply_theme()
        self.reload_sets()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_LG + 4, SPACE_MD, SPACE_LG + 4, SPACE_MD)
        layout.setSpacing(SPACE_MD)

        # --- Header ---
        self.header = PageHeader("题库", "选择一个题目集开始")
        self.set_combo = ComboBox(self)
        self.set_combo.setFixedWidth(196)
        self.set_combo.setFixedHeight(32)
        self.set_combo.currentIndexChanged.connect(self._load_problems)
        self.refresh_button = FlatButton("刷新", "ghost", parent=self)
        self.refresh_button.setFixedHeight(32)
        self.refresh_button.clicked.connect(self._refresh_sets)
        self.header.add_action(self.set_combo)
        self.header.add_action(self.refresh_button)
        layout.addWidget(self.header)

        # --- Three column workspace ---
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setHandleWidth(10)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setStyleSheet("QSplitter::handle { background: transparent; }")

        # Left: list panel
        left = Card(self, padding=SPACE_MD)
        left.setMinimumWidth(232)
        left.setMaximumWidth(300)
        left_layout = left.layout_
        left_layout.setSpacing(SPACE_SM)

        chips_holder = QWidget(left)
        self.chip_layout = FlowLayout(chips_holder, margin=0, spacing=5)
        self.chips: dict[str, FilterChip] = {}
        for key, label in FILTER_LABELS:
            chip = FilterChip(label, key, chips_holder)
            chip.clicked.connect(lambda _c=False, k=key: self._on_filter_clicked(k))
            self.chips[key] = chip
            self.chip_layout.addWidget(chip)
        left_layout.addWidget(chips_holder)

        self.search_edit = SearchLineEdit(left)
        self.search_edit.setPlaceholderText("搜索题目标题…")
        self.search_edit.setFixedHeight(32)
        self.search_edit.textChanged.connect(self._on_search_changed)
        left_layout.addWidget(self.search_edit)

        self.list_scroll = QScrollArea(left)
        self.list_scroll.setWidgetResizable(True)
        self.list_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.list_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_container = QWidget()
        self.list_container.setObjectName("problemListContainer")
        self.list_container.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.list_layout = QVBoxLayout(self.list_container)
        self.list_layout.setContentsMargins(0, 0, 2, 0)
        self.list_layout.setSpacing(2)
        self.list_layout.addStretch(1)
        self.list_scroll.setWidget(self.list_container)
        left_layout.addWidget(self.list_scroll, 1)

        self.empty_list = EmptyState(
            "没有匹配的题目", "调整筛选条件，或先在「刷新题目集」拉取数据", "", left
        )
        self.empty_list.hide()
        left_layout.addWidget(self.empty_list)

        footer = QHBoxLayout()
        footer.setSpacing(SPACE_XS)
        self.selection_label = QLabel("0 题", left)
        self.selection_label.setFont(QFont(FONT_UI, 8))
        self.check_all_button = FlatButton("全选", "ghost", parent=left)
        self.check_all_button.setFixedHeight(26)
        self.check_all_button.clicked.connect(self._check_all_visible)
        self.clear_checks_button = FlatButton("清空", "ghost", parent=left)
        self.clear_checks_button.setFixedHeight(26)
        self.clear_checks_button.clicked.connect(self._clear_checks)
        footer.addWidget(self.selection_label, 1)
        footer.addWidget(self.check_all_button)
        footer.addWidget(self.clear_checks_button)
        left_layout.addLayout(footer)
        self.left_card = left

        # Middle: statement
        middle = Card(self, padding=SPACE_LG)
        middle_layout = middle.layout_
        middle_layout.setSpacing(SPACE_SM)

        stmt_head = QHBoxLayout()
        stmt_head.setSpacing(SPACE_SM)
        self.title_label = QLabel("请选择题目", middle)
        self.title_label.setFont(QFont(FONT_UI, 13, QFont.Weight.DemiBold))
        self.title_label.setWordWrap(True)
        self.score_pill = StatusPill("unattempted", "— 分", middle)
        self.state_pill = StatusPill("unattempted", "未做", middle)
        stmt_head.addWidget(self.title_label, 1)
        stmt_head.addWidget(self.score_pill, 0, Qt.AlignmentFlag.AlignTop)
        stmt_head.addWidget(self.state_pill, 0, Qt.AlignmentFlag.AlignTop)
        middle_layout.addLayout(stmt_head)

        self.meta_label = QLabel("", middle)
        self.meta_label.setFont(QFont(FONT_UI, 8))
        middle_layout.addWidget(self.meta_label)

        self.statement_view = TextBrowser(middle)
        self.statement_view.setOpenExternalLinks(False)
        self.statement_view.setFrameShape(QFrame.Shape.NoFrame)
        self.statement_view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.statement_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        middle_layout.addWidget(self.statement_view, 1)
        self.middle_card = middle

        # Right: code + judge
        right = QWidget(self)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(SPACE_MD)

        code_card = Card(right, padding=SPACE_MD)
        code_layout = code_card.layout_
        code_layout.setSpacing(SPACE_SM)

        code_head = QHBoxLayout()
        code_head.setSpacing(SPACE_SM)
        self.code_title = QLabel("代码", code_card)
        self.code_title.setFont(QFont(FONT_UI, 10, QFont.Weight.DemiBold))
        code_head.addWidget(self.code_title)
        code_head.addStretch(1)
        self.language_combo = ComboBox(code_card)
        self.language_combo.addItem("Python 3", userData="PYTHON3")
        self.language_combo.addItem("C++ (GXX)", userData="GXX")
        self.language_combo.setFixedWidth(118)
        self.language_combo.setFixedHeight(30)
        self.language_combo.currentIndexChanged.connect(self._on_language_changed)
        code_head.addWidget(self.language_combo)
        self.solve_button = FlatButton("解题", "primary", parent=code_card)
        self.solve_button.clicked.connect(self._solve_current)
        code_head.addWidget(self.solve_button)
        code_layout.addLayout(code_head)

        self.editor = CodeEditor(code_card)
        self.editor.setMinimumHeight(170)
        code_layout.addWidget(self.editor, 1)

        self.code_card = code_card
        right_layout.addWidget(code_card, 3)

        judge_card = Card(right, padding=SPACE_MD)
        judge_layout = judge_card.layout_
        judge_layout.setSpacing(SPACE_SM)
        judge_head = QHBoxLayout()
        self.judge_title = QLabel("判题", judge_card)
        self.judge_title.setFont(QFont(FONT_UI, 10, QFont.Weight.DemiBold))
        judge_head.addWidget(self.judge_title)
        judge_head.addStretch(1)
        self.judge_hint = QLabel("", judge_card)
        self.judge_hint.setFont(QFont(FONT_UI, 8))
        judge_head.addWidget(self.judge_hint)
        judge_layout.addLayout(judge_head)

        self.judge_panel = JudgePanel(judge_card)
        judge_layout.addWidget(self.judge_panel, 1)
        self.judge_card = judge_card
        right_layout.addWidget(judge_card, 2)

        self.splitter.addWidget(left)
        self.splitter.addWidget(middle)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 4)
        self.splitter.setStretchFactor(2, 5)
        self.splitter.setSizes([250, 430, 480])
        layout.addWidget(self.splitter, 1)

        # --- Queue bar + drawer ---
        self.queue_drawer = QFrame(self)
        self.queue_drawer.setObjectName("queueDrawer")
        self.queue_drawer.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.queue_drawer_layout = QVBoxLayout(self.queue_drawer)
        self.queue_drawer_layout.setContentsMargins(SPACE_SM, SPACE_SM, SPACE_SM, SPACE_SM)
        self.queue_drawer_layout.setSpacing(0)
        self.queue_drawer.setMaximumHeight(220)
        self.queue_drawer.hide()
        layout.addWidget(self.queue_drawer)

        self.queue_bar = _QueueBar(self)
        self.queue_bar.hide()
        layout.addWidget(self.queue_bar)

    # ------------------------------------------------------------- signals
    def _connect_signals(self) -> None:
        self.coordinator.task_started.connect(self._on_task_started)
        self.coordinator.task_done.connect(self._on_task_done)
        self.coordinator.batch_done.connect(self._on_batch_done)
        self.coordinator.queue.changed.connect(self._sync_queue)
        self.queue_bar.toggle_requested.connect(self._toggle_queue_drawer)
        self.queue_bar.cancel_all_requested.connect(self.coordinator.cancel_all)

        self.judge_panel.submit_requested.connect(self._submit_current)
        self.judge_panel.repair_requested.connect(self._repair_current)
        self.judge_panel.verify_requested.connect(self._verify_current)

        bus.problem_sets_loaded.connect(lambda _sets: self.reload_sets())
        bus.session_changed.connect(lambda _ok: self.reload_sets())
        bus.progress_changed.connect(self._on_progress_changed)
        theme_signals.changed.connect(self._apply_theme)

    # --------------------------------------------------------------- theme
    def _apply_theme(self) -> None:
        pal = palette()
        apply_page_surface(self)
        self._style_scroll_areas()
        self.header.apply_theme()
        for card in (self.left_card, self.middle_card, self.code_card, self.judge_card):
            card.apply_theme()
        self.empty_list.apply_theme()
        self.list_container.setStyleSheet("background: transparent;")
        self.statement_view.setStyleSheet(
            f"QTextBrowser {{ background: transparent; border: none; color: {pal.text}; }}"
        )
        self.title_label.setStyleSheet(f"color: {pal.text}; background: transparent;")
        self.meta_label.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")
        self.code_title.setStyleSheet(f"color: {pal.text}; background: transparent;")
        self.judge_title.setStyleSheet(f"color: {pal.text}; background: transparent;")
        self.judge_hint.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")
        self.selection_label.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")
        self.search_edit.setStyleSheet(
            f"SearchLineEdit {{ background: {pal.surface_alt}; color: {pal.text}; "
            f"border: 1px solid {pal.border}; border-radius: {RADIUS_MD}px; padding: 0 8px; }}"
        )
        for chip in self.chips.values():
            chip.apply_theme()
        for row in self._rows.values():
            row.apply_theme()
        self.editor.apply_theme()
        self.judge_panel.apply_theme()
        self.queue_bar.apply_theme()
        self.queue_drawer.setStyleSheet(
            f"QFrame#queueDrawer {{ background: {pal.surface}; border: 1px solid {pal.border}; "
            f"border-radius: {RADIUS_MD}px; }}"
        )
        for entry in self._queue_rows.values():
            entry.setStyleSheet(f"QFrame {{ background: transparent; border: none; }}")
        self._refresh_judge_panel()
        self._update_primary_actions()

    def _style_scroll_areas(self) -> None:
        from app.ui.theme.theme_manager import style_scrollbars

        for area in (self.list_scroll, self.statement_view):
            style_scrollbars(area)
        self.list_scroll.setStyleSheet(
            self.list_scroll.styleSheet()
            + "QScrollArea { background: transparent; border: none; }"
            + "QScrollArea > QWidget > QWidget { background: transparent; }"
        )
        self.list_scroll.viewport().setAutoFillBackground(False)
        self.list_container.setAutoFillBackground(False)

    # ------------------------------------------------------------ data load
    def reload_sets(self) -> None:
        with connect() as conn:
            rows = conn.execute("SELECT id, title FROM problem_sets ORDER BY cached_at DESC").fetchall()
        current = str(self.set_combo.currentData() or "")
        self.set_combo.blockSignals(True)
        self.set_combo.clear()
        for row in rows:
            self.set_combo.addItem(row["title"] or row["id"], userData=row["id"])
        if current:
            index = self.set_combo.findData(current)
            if index >= 0:
                self.set_combo.setCurrentIndex(index)
        self.set_combo.blockSignals(False)
        self._load_problems()

    def refresh_status(self) -> None:
        """Refresh submission states without dropping the current selection or editor buffer."""
        current_id = self._current.id if self._current else ""
        self._info_map = load_problem_info_map()
        self._rebuild_list()
        self._update_header_subtitle()
        if current_id and current_id in self._rows:
            for pid, row in self._rows.items():
                row.set_selected(pid == current_id)
            problem = next((p for p in self._visible if p.id == current_id), None)
            if problem is not None:
                self._current = problem
                self._render_problem_meta(problem)
        elif self._visible and not current_id:
            self._select_problem(self._visible[0].id)

    def _on_progress_changed(self) -> None:
        """A submission was recorded or judged somewhere: refresh status in place."""
        self.refresh_status()

    def _render_problem_meta(self, problem: Problem) -> None:
        info = self._info_map.get(problem.id)
        state = classify(problem, info)
        self.title_label.setText(problem.title or problem.id)
        self.score_pill.set_kind("neutral", f"{problem.score:g} 分" if problem.score else "— 分")
        self.state_pill.set_kind(state, status_style(state)[0])

    def _refresh_sets(self) -> None:
        window = self.window()
        exams = getattr(window, "exams_interface", None)
        if exams is not None:
            exams.refresh_all()
            self.header.set_subtitle("正在从 PTA 同步题目与做题记录…")

    def _load_problems(self) -> None:
        psid = str(self.set_combo.currentData() or "")
        with connect() as conn:
            row = conn.execute("SELECT exam_id FROM problem_sets WHERE id=?", (psid,)).fetchone()
        self.exam_id = str(row["exam_id"] or "") if row else ""
        self._problems = PtaClient.load_cached_problems(psid) if psid else []
        self._info_map = load_problem_info_map()
        self._checked.clear()
        self._rebuild_list()
        self._update_header_subtitle()
        if self._visible:
            self._select_problem(self._visible[0].id)
        else:
            self._current = None
            self.title_label.setText("请选择题目")
            self.statement_view.setHtml(
                f'<div style="color:{palette().text_tertiary};font-size:13px;">'
                f"当前筛选下没有题目。调整筛选条件，或先刷新题目集。</div>"
            )
            self.editor.clear()
            self._refresh_judge_panel()

    def _update_header_subtitle(self) -> None:
        total = len(self._problems)
        if not total:
            self.header.set_subtitle("暂无缓存题目，点击「刷新」拉取")
            return
        psid = str(self.set_combo.currentData() or "")
        progress = progress_for(psid, self._info_map)
        percent = int(progress.percent * 100)
        self.header.set_subtitle(
            f"{total} 题 · 已通过 {progress.accepted} · 已尝试 {progress.attempted} · {percent}%"
        )

    # ------------------------------------------------------------ list build
    def _rebuild_list(self) -> None:
        while self.list_layout.count() > 1:
            item = self.list_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                # Detach from the parent before deleting, otherwise the stale row
                # keeps painting at its old geometry until deleteLater runs.
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self._rows.clear()

        self._visible = filter_problems(self._problems, self._info_map, self._filter_key, self._keyword)
        for problem in self._visible:
            info = self._info_map.get(problem.id)
            state = classify(problem, info)
            row = ProblemRow(
                problem,
                state,
                selected=bool(self._current and problem.id == self._current.id),
                checked=problem.id in self._checked,
                extra_tests=len(PtaClient.get_custom_tests(problem.id)),
                last_score=info.last_score if info else None,
                parent=self.list_container,
            )
            row.clicked.connect(self._on_row_clicked)
            row.star_toggled.connect(self._on_star_toggled)
            row.check_toggled.connect(self._on_check_toggled)
            self.list_layout.insertWidget(self.list_layout.count() - 1, row)
            row.show()  # children created after the parent is visible start hidden
            self._rows[problem.id] = row

        self.empty_list.setVisible(not self._visible)
        self.list_scroll.setVisible(bool(self._visible))
        self._update_selection_label()

    def _update_selection_label(self) -> None:
        total = len(self._visible)
        checked = len(self._checked)
        if checked:
            self.selection_label.setText(f"已选 {checked} / {total} 题")
        else:
            self.selection_label.setText(f"共 {total} 题")
        self.check_all_button.setEnabled(total > 0)
        self.clear_checks_button.setEnabled(checked > 0)
        self._update_primary_actions()

    def _update_primary_actions(self) -> None:
        """Keep exactly one primary action: solve until local verification passes, then submit."""
        has_code = bool(self.editor.toPlainText().strip())
        state = self._judge.get(self._current.id) if self._current else None
        verified = bool(state and state.kind == "local" and not state.failing)
        accepted = bool(state and state.kind == "done" and state.status == "ACCEPTED")
        checked = len(self._checked)
        if checked:
            self.solve_button.setText(f"解题选中 {checked} 题")
        else:
            self.solve_button.setText("重新解题" if has_code else "解题")
        if accepted:
            self.solve_button.set_variant("secondary")
            self.judge_panel.submit_button.set_variant("secondary")
        elif verified:
            self.solve_button.set_variant("secondary")
            self.judge_panel.submit_button.set_variant("primary")
        else:
            self.solve_button.set_variant("primary")
            self.judge_panel.submit_button.set_variant("secondary")
        self.judge_panel.submit_button.setEnabled(has_code)

    # ------------------------------------------------------------- filters
    def _on_filter_clicked(self, key: str) -> None:
        self._filter_key = key
        for chip_key, chip in self.chips.items():
            chip.set_active(chip_key == key)
        self._rebuild_list()
        if self._visible:
            self._select_problem(self._visible[0].id)

    def _on_search_changed(self, text: str) -> None:
        self._keyword = text
        self._rebuild_list()

    def _check_all_visible(self) -> None:
        for problem in self._visible:
            self._checked.add(problem.id)
            row = self._rows.get(problem.id)
            if row is not None:
                row.set_checked(True)
        self._update_selection_label()

    def _clear_checks(self) -> None:
        self._checked.clear()
        for row in self._rows.values():
            row.set_checked(False)
        self._update_selection_label()

    def _on_check_toggled(self, problem_id: str, checked: bool) -> None:
        if checked:
            self._checked.add(problem_id)
        else:
            self._checked.discard(problem_id)
        self._update_selection_label()

    def _on_star_toggled(self, problem_id: str, starred: bool) -> None:
        PtaClient.set_starred(problem_id, starred)
        if self._filter_key == "starred":
            self._rebuild_list()

    # ------------------------------------------------------------ selection
    def _on_row_clicked(self, problem_id: str) -> None:
        self._select_problem(problem_id)

    def _select_problem(self, problem_id: str) -> None:
        problem = next((p for p in self._visible if p.id == problem_id), None)
        if problem is None:
            return
        self._current = problem
        for pid, row in self._rows.items():
            row.set_selected(pid == problem_id)
        self._render_problem(problem)

    def _render_problem(self, problem: Problem) -> None:
        info = self._info_map.get(problem.id)
        state = classify(problem, info)
        self.title_label.setText(problem.title or problem.id)
        self.score_pill.set_kind("neutral", f"{problem.score:g} 分" if problem.score else "— 分")
        self.state_pill.set_kind(state, status_style(state)[0])

        type_label = {
            "PROGRAMMING": "编程题", "MULTIPLE_CHOICE": "单选题",
            "MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER": "多选题",
            "TRUE_OR_FALSE": "判断题", "FILL_IN_THE_BLANK": "填空题",
        }.get(problem.problem_type.value, problem.problem_type.value)
        extras = []
        if info and info.submit_count:
            extras.append(f"最近判题 {info.last_status or '—'}")
        if problem.samples:
            extras.append(f"{len(problem.samples)} 组样例")
        if problem.problem_type not in OBJECTIVE_TYPES and not problem.samples:
            extras.append("无样例，仅静态审查")
        self.meta_label.setText(" · ".join([type_label] + extras))
        self.meta_label.setVisible(bool(self.meta_label.text()))

        self.statement_view.setHtml(render_statement(problem.content))
        self.statement_view.verticalScrollBar().setValue(0)

        saved_code = self._saved_code(problem.id)
        self.editor.setPlainText(saved_code)
        self.editor.verticalScrollBar().setValue(0)
        self._refresh_judge_panel()
        self._update_primary_actions()

    def _saved_code(self, problem_id: str) -> str:
        result = self._results.get(problem_id)
        if result is not None and result.code:
            return result.code
        with connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM answers WHERE problem_id=?", (problem_id,)
            ).fetchone()
        if row is None:
            return ""
        try:
            payload = json.loads(row["payload_json"] or "{}")
        except ValueError:
            return ""
        return str(payload.get("program") or "")

    # -------------------------------------------------------------- solving
    def _solve_current(self) -> None:
        if not self._current:
            InfoBar.warning("无题目", "请先选择题目", parent=self)
            return
        targets = (
            [p for p in self._visible if p.id in self._checked] if self._checked else [self._current]
        )
        samples_map = {p.id: PtaClient.get_custom_tests(p.id) for p in targets}
        self.coordinator.solve_batch(targets, self.language, samples_map)
        self._update_judge_for_solving(targets)

    def _update_judge_for_solving(self, targets: list[Problem]) -> None:
        if self._current and any(p.id == self._current.id for p in targets):
            self._judge[self._current.id] = JudgeState(
                kind="judging", title="正在解题…", detail="模型生成 → 静态审查 → 沙箱验证",
            )
            self._refresh_judge_panel()

    @property
    def language(self) -> str:
        return str(self.language_combo.currentData() or "PYTHON3")

    def _on_language_changed(self) -> None:
        self.editor.set_language(self.language)

    def _on_task_started(self, problem_id: str) -> None:
        if self._current and problem_id == self._current.id:
            self._judge[problem_id] = JudgeState(kind="judging", title="正在解题…",
                                                 detail="模型生成 → 静态审查 → 沙箱验证")
            self._refresh_judge_panel()

    def _on_task_done(self, result: SolveResult) -> None:
        self._results[result.problem_id] = result
        if result.ok:
            with connect() as conn:
                conn.execute(
                    """
                    INSERT INTO answers (problem_id, payload_json, source)
                    VALUES (?, ?, 'AI')
                    ON CONFLICT(problem_id) DO UPDATE SET
                        payload_json=excluded.payload_json, source='AI',
                        updated_at=datetime('now')
                    """,
                    (result.problem_id, json.dumps(result.payload, ensure_ascii=False)),
                )
        cases = [
            CaseRow(
                name=str(c.get("name") or f"样例 {i}"),
                status=str(c.get("status") or ""),
                elapsed_ms=float(c.get("elapsed_ms") or 0),
                expected=str(c.get("expected") or ""),
                actual=str(c.get("actual") or ""),
                stderr=str(c.get("stderr") or ""),
            )
            for i, c in enumerate(result.cases, 1)
        ]
        failing = [c for c in cases if c.status != "AC"]
        if result.ok:
            title = "本地验证通过" if result.status == "AC" else "已生成（未验证）"
            detail = result.detail
        else:
            title = status_meta(result.status)[0]
            detail = result.detail
        self._judge[result.problem_id] = JudgeState(
            kind="local" if result.ok else "error",
            title=title,
            detail=detail,
            status=result.status,
            cases=cases,
            failing=failing,
        )
        row = self._rows.get(result.problem_id)
        if row is not None and result.ok:
            row.refresh_state("accepted" if result.status == "AC" else "not_full", None)

        if self._current and result.problem_id == self._current.id:
            if result.code:
                self.editor.setPlainText(result.code)
                self.editor.verticalScrollBar().setValue(0)
            self._refresh_judge_panel()
            self._update_primary_actions()

    def _on_batch_done(self, results: list[SolveResult]) -> None:
        ok = sum(1 for r in results if r.ok)
        total = len(results)
        if total == 1:
            result = results[0]
            detail = f"{status_meta(result.status)[0]} · {result.detail[:80]}"
            InfoBar.success("解题完成" if result.ok else "解题未通过", detail, parent=self)
        else:
            InfoBar.success(
                "批量解题完成", f"{ok}/{total} 题通过本地验证", parent=self
            )
        self._load_problems_keep_selection()

    def _load_problems_keep_selection(self) -> None:
        current_id = self._current.id if self._current else ""
        self._info_map = load_problem_info_map()
        self._rebuild_list()
        if current_id and current_id in self._rows:
            self._select_problem(current_id)
        elif self._visible:
            self._select_problem(self._visible[0].id)

    # -------------------------------------------------------------- actions
    def _run_action(self, mode: str) -> None:
        problem = self._current
        if problem is None:
            InfoBar.warning("无题目", "请先选择题目", parent=self)
            return
        if not self.exam_id:
            InfoBar.warning("缺少 exam_id", "请先在「试卷与题库」刷新题目集", parent=self)
            return
        if self._action_thread is not None and self._action_thread.isRunning():
            return
        code = self.editor.toPlainText().strip()
        if mode in ("verify", "submit_edited", "repair") and not code:
            InfoBar.warning("无代码", "请先解题或手工输入代码", parent=self)
            return

        self._action_mode = mode
        self._judge[problem.id] = JudgeState(
            kind="judging",
            title={"verify": "正在本地验证…", "submit_edited": "正在提交并判题…",
                   "repair": "正在回灌修复…", "end": "正在交卷…"}.get(mode, "处理中…"),
            detail="",
        )
        self._refresh_judge_panel()

        self._action_thread = QThread(self)
        self._action_worker = _ActionWorker(
            self.submitter, self.feedback_loop, mode, self.exam_id,
            problem, code, self.language, PtaClient.get_custom_tests(problem.id),
        )
        self._action_worker.moveToThread(self._action_thread)
        self._action_thread.started.connect(self._action_worker.run)
        self._action_worker.signals.done.connect(self._on_action_done)
        self._action_worker.signals.done.connect(self._action_thread.quit)
        self._action_thread.finished.connect(self._cleanup_action_thread)
        self._action_thread.start()

    def _cleanup_action_thread(self) -> None:
        self._action_thread = None
        self._action_worker = None

    def _verify_current(self) -> None:
        self._run_action("verify")

    def _submit_current(self) -> None:
        self._run_action("submit_edited")

    def _repair_current(self) -> None:
        self._run_action("repair")

    def _end_exam(self) -> None:
        from qfluentwidgets import MessageBox

        box = MessageBox(
            "确认交卷",
            "交卷后客观题无法修改，且交卷前无法自查对错。确定要交卷吗？",
            self,
        )
        box.yesButton.setText("确认交卷")
        box.cancelButton.setText("取消")
        if box.exec() == QDialog.DialogCode.Accepted:
            self._run_action("end")

    def _on_action_done(self, payload: object, error: str | None) -> None:
        mode = self._action_mode
        problem = self._current
        if error:
            if problem is not None:
                self._judge[problem.id] = JudgeState(kind="error", title="操作失败", detail=error)
                self._refresh_judge_panel()
            InfoBar.warning("操作失败", error, parent=self)
            return
        if isinstance(payload, dict) and payload.get("ended"):
            InfoBar.success("已交卷", "本场考试已提交", parent=self)
            return
        if isinstance(payload, RepairOutcome):
            if problem is not None:
                self._apply_outcome(problem, payload, mode)
            if mode == "verify":
                self._update_primary_actions()
                return
            title = "判题通过" if payload.judge_status == "ACCEPTED" else "判题完成"
            detail = f"{status_meta(payload.judge_status or payload.status)[0]}"
            if payload.score is not None:
                detail += f" · 得分 {payload.score:g}"
            if payload.judge_status == "ACCEPTED":
                InfoBar.success(title, detail, parent=self)
            else:
                InfoBar.warning(title, detail, parent=self)
            self._load_problems_keep_selection()

    def _apply_outcome(self, problem: Problem, outcome: RepairOutcome, mode: str) -> None:
        if outcome.code:
            self.editor.setPlainText(outcome.code)
        cases = [
            CaseRow(
                name=str(c.get("name") or f"用例 {i}"),
                status=str(c.get("status") or ""),
                elapsed_ms=float(c.get("elapsed_ms") or 0),
                expected=str(c.get("expected") or ""),
                actual=str(c.get("actual") or ""),
                stderr=str(c.get("stderr") or ""),
            )
            for i, c in enumerate(outcome.cases, 1)
        ]
        failing = [
            CaseRow(
                name=str(c.get("name") or f"用例 {i}"),
                status=str(c.get("status") or ""),
                elapsed_ms=float(c.get("elapsed_ms") or 0),
                expected=str(c.get("expected") or ""),
                actual=str(c.get("actual") or ""),
                stderr=str(c.get("stderr") or ""),
            )
            for i, c in enumerate(outcome.failing, 1)
        ]
        if mode == "verify":
            if outcome.ok:
                state = JudgeState(kind="local", title="本地验证通过", detail=outcome.detail,
                                   status=outcome.status, cases=cases)
            else:
                state = JudgeState(kind="error", title="本地验证未通过", detail=outcome.detail,
                                   status=outcome.status, cases=cases, failing=failing)
        else:
            judge_status = outcome.judge_status or outcome.status
            label = status_meta(judge_status)[0]
            score_text = f" · 得分 {outcome.score:g}" if outcome.score is not None else ""
            if outcome.ok:
                state = JudgeState(kind="done", title=f"判题通过 · {label}{score_text}",
                                   detail=outcome.detail, status=judge_status,
                                   score=outcome.score, cases=cases)
            else:
                state = JudgeState(kind="error", title=f"判题未通过 · {label}{score_text}",
                                   detail=outcome.detail, status=judge_status,
                                   score=outcome.score, cases=cases, failing=failing)
        self._judge[problem.id] = state
        self._refresh_judge_panel()

    def _refresh_judge_panel(self) -> None:
        if self._current is None:
            self.judge_panel.set_state(JudgeState())
            self.judge_hint.setText("")
            return
        state = self._judge.get(self._current.id)
        if state is None or state.kind == "idle":
            state = self._official_judge_state(self._current) or state or JudgeState()
            self._judge[self._current.id] = state
        self.judge_panel.set_state(state)
        if state.cases:
            self.judge_hint.setText(f"{len(state.cases)} 个用例")
        elif state.kind == "judging":
            self.judge_hint.setText("进行中")
        else:
            self.judge_hint.setText("")

    def _official_judge_state(self, problem: Problem) -> JudgeState | None:
        """Build a judge state from the latest recorded submission so history is visible on select."""
        info = self._info_map.get(problem.id)
        if info is None or not info.submit_count:
            return None
        with connect() as conn:
            row = conn.execute(
                "SELECT id, status, score, detail_json, created_at FROM submissions "
                "WHERE problem_set_problem_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (problem.id,),
            ).fetchone()
        if row is None:
            return None
        status = str(row["status"] or "")
        score = row["score"]
        label = status_meta(status)[0]
        score_text = f" · 得分 {float(score):g}" if score is not None else ""
        cases: list[CaseRow] = []
        failing: list[CaseRow] = []
        try:
            detail = json.loads(row["detail_json"] or "{}")
        except ValueError:
            detail = {}
        for index, item in enumerate(detail.get("cases") or [], 1):
            if not isinstance(item, dict):
                continue
            case = CaseRow(
                name=str(item.get("name") or item.get("case") or f"用例 {index}"),
                status=str(item.get("result") or item.get("status") or ""),
                elapsed_ms=float(item.get("time_ms") or item.get("elapsed_ms") or 0),
                expected=str(item.get("expected") or ""),
                actual=str(item.get("stdout") or item.get("actual") or ""),
                stderr=str(item.get("stderr") or item.get("error") or ""),
            )
            cases.append(case)
            if case.status not in ("AC", "ACCEPTED", ""):
                failing.append(case)
        if not cases and detail.get("failing"):
            for index, item in enumerate(detail["failing"], 1):
                if not isinstance(item, dict):
                    continue
                failing.append(CaseRow(
                    name=f"用例 {item.get('case') or index}",
                    status=str(item.get("result") or ""),
                    elapsed_ms=float(item.get("time_ms") or 0),
                    actual=str(item.get("stdout") or ""),
                    stderr=str(item.get("stderr") or item.get("error") or ""),
                ))
        accepted = status == "ACCEPTED"
        return JudgeState(
            kind="done" if accepted else "error",
            title=f"最近判题 · {label}{score_text}",
            detail=f"提交于 {str(row['created_at'] or '')[:19]}",
            status=status,
            score=float(score) if score is not None else None,
            cases=cases,
            failing=failing,
        )

    # ---------------------------------------------------------------- queue
    def _toggle_queue_drawer(self) -> None:
        self._queue_expanded = not self._queue_expanded
        self.queue_drawer.setVisible(self._queue_expanded)
        self._sync_queue()

    def _sync_queue(self) -> None:
        queue = self.coordinator.queue
        entries = queue.entries()
        if not entries:
            self.queue_bar.hide()
            self.queue_drawer.hide()
            self._queue_expanded = False
            return
        finished, total, running = queue.counts()
        active = queue.active()
        self.queue_bar.show()
        self.queue_bar.set_summary(
            f"队列 {finished}/{total}",
            f"运行中 {running}" if running else ("已完成" if not active else "排队中"),
            active,
            self._queue_expanded,
        )

        existing = set(self._queue_rows)
        wanted = {e.problem_id for e in entries}
        for pid in existing - wanted:
            row = self._queue_rows.pop(pid)
            row.hide()
            row.setParent(None)
            row.deleteLater()
        for entry in entries:
            row = self._queue_rows.get(entry.problem_id)
            if row is None:
                row = _QueueEntryRow(entry.problem_id, self.queue_drawer)
                row.cancel_clicked.connect(self.coordinator.cancel_task)
                self.queue_drawer_layout.addWidget(row)
                self._queue_rows[entry.problem_id] = row
            row.update_entry(entry.title, entry.state, entry.status)

    def _clear_queue_rows(self) -> None:
        for row in self._queue_rows.values():
            row.hide()
            row.setParent(None)
            row.deleteLater()
        self._queue_rows.clear()

    # ------------------------------------------------------------ shortcuts
    def focus_search(self) -> None:
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def solve_selected_or_current(self) -> None:
        self._solve_current()

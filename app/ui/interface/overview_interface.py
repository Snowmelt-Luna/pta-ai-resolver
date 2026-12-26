"""工作台：继续学习、题目集进度、运行队列与最近判题。"""

from __future__ import annotations

from datetime import datetime, timedelta

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout, QWidget

from app.core.events import bus
from app.core.pta.client import PtaClient
from app.core.pta.models import Problem
from app.core.pta.progress import SetProgress, load_set_progress, overall_progress
from app.core.pta.session import SessionKeeper
from app.core.pta.status import classify, load_problem_info_map
from app.infra.config import Settings
from app.infra.db import connect
from app.infra.secure_store import SecretStore
from app.ui.theme.theme_manager import theme_signals
from app.ui.theme.tokens import (
    FONT_MONO,
    FONT_UI,
    RADIUS_MD,
    SPACE_LG,
    SPACE_MD,
    SPACE_SM,
    SPACE_XS,
    palette,
)
from app.ui.widgets.components import (
    Card,
    EmptyState,
    FlatButton,
    MetricTile,
    PageHeader,
    PageScroll,
    StatusPill,
)


class _ContinueCard(Card):
    """Hero card: current problem set progress + resume action."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, padding=SPACE_LG)
        layout = self.layout_
        layout.setSpacing(SPACE_MD)

        top = QHBoxLayout()
        top.setSpacing(SPACE_SM)
        self.set_label = QLabel("当前题目集", self)
        self.set_label.setFont(QFont(FONT_UI, 9, QFont.Weight.DemiBold))
        top.addWidget(self.set_label)
        self.status_pill = StatusPill("unattempted", "未开始", self)
        top.addWidget(self.status_pill)
        top.addStretch(1)
        layout.addLayout(top)

        self.title_label = QLabel("尚未拉取题目集", self)
        self.title_label.setFont(QFont(FONT_UI, 15, QFont.Weight.DemiBold))
        self.title_label.setWordWrap(True)
        layout.addWidget(self.title_label)

        self.progress_text = QLabel("", self)
        self.progress_text.setFont(QFont(FONT_UI, 9))
        layout.addWidget(self.progress_text)

        self.progress = QProgressBar(self)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        layout.addWidget(self.progress)

        row = QHBoxLayout()
        row.setSpacing(SPACE_SM)
        self.next_label = QLabel("", self)
        self.next_label.setFont(QFont(FONT_UI, 9))
        row.addWidget(self.next_label, 1)
        self.resume_button = FlatButton("继续做题", "primary", parent=self)
        self.resume_button.setEnabled(False)
        row.addWidget(self.resume_button)
        layout.addLayout(row)

    def apply_theme(self) -> None:
        super().apply_theme()
        pal = palette()
        self.set_label.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")
        self.title_label.setStyleSheet(f"color: {pal.text}; background: transparent;")
        self.progress_text.setStyleSheet(f"color: {pal.text_secondary}; background: transparent;")
        self.next_label.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")
        self.progress.setStyleSheet(
            f"QProgressBar {{ background: {pal.surface_alt}; border: none; border-radius: 3px; }}"
            f"QProgressBar::chunk {{ background: {pal.accent}; border-radius: 3px; }}"
        )
        self.status_pill.apply_theme()


class _SetProgressRow(QFrame):
    """One problem set: title, counts, thin progress bar; clickable."""

    clicked = pyqtSignal(str)

    def __init__(self, item: SetProgress, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.problem_set_id = item.problem_set_id
        self._percent = item.percent
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("setProgressRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_SM, SPACE_SM, SPACE_SM, SPACE_SM)
        layout.setSpacing(4)

        head = QHBoxLayout()
        head.setSpacing(SPACE_SM)
        self.title_label = QLabel(item.title[:30], self)
        self.title_label.setFont(QFont(FONT_UI, 9))
        self.count_label = QLabel("", self)
        self.count_label.setFont(QFont(FONT_MONO, 8))
        head.addWidget(self.title_label, 1)
        head.addWidget(self.count_label)
        layout.addLayout(head)

        self.bar = QProgressBar(self)
        self.bar.setRange(0, 100)
        self.bar.setValue(int(item.percent * 100))
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(4)
        layout.addWidget(self.bar)
        self._hover = False
        self.update_item(item)

    def update_item(self, item: SetProgress) -> None:
        pal = palette()
        self._percent = item.percent
        self.title_label.setText(item.title[:30])
        self.count_label.setText(f"{item.accepted}/{item.total}")
        self.bar.setValue(int(item.percent * 100))
        self.bar.setStyleSheet(
            f"QProgressBar {{ background: {pal.surface_alt}; border: none; border-radius: 2px; }}"
            f"QProgressBar::chunk {{ background: {pal.success if item.is_complete else pal.accent}; "
            f"border-radius: 2px; }}"
        )
        self.apply_theme()

    def enterEvent(self, event) -> None:  # type: ignore[override]
        self._hover = True
        self.apply_theme()

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        self._hover = False
        self.apply_theme()

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.problem_set_id)

    def apply_theme(self) -> None:
        pal = palette()
        bg = pal.hover if self._hover else "transparent"
        self.setStyleSheet(
            f"QFrame#setProgressRow {{ background: {bg}; border: none; border-radius: {RADIUS_MD}px; }}"
        )
        self.title_label.setStyleSheet(f"color: {pal.text}; background: transparent;")
        self.count_label.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")


class _SetsCard(Card):
    """All problem sets with live completion, shared aggregation with the stats page."""

    set_clicked = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, padding=SPACE_LG)
        layout = self.layout_
        layout.setSpacing(SPACE_XS)
        head = QHBoxLayout()
        head.setSpacing(SPACE_SM)
        self.title_label = QLabel("题目集进度", self)
        self.title_label.setFont(QFont(FONT_UI, 10, QFont.Weight.DemiBold))
        self.overall_label = QLabel("", self)
        self.overall_label.setFont(QFont(FONT_UI, 8))
        head.addWidget(self.title_label)
        head.addStretch(1)
        head.addWidget(self.overall_label)
        layout.addLayout(head)
        self.rows_box = QVBoxLayout()
        self.rows_box.setSpacing(2)
        layout.addLayout(self.rows_box)
        self._rows: dict[str, _SetProgressRow] = {}

    def set_data(self, items: list[SetProgress], overall: SetProgress) -> None:
        self.overall_label.setText(
            f"共 {len(items)} 个 · 已通过 {overall.accepted}/{overall.total}"
        )
        wanted = {item.problem_set_id for item in items}
        for psid in list(self._rows):
            if psid not in wanted:
                row = self._rows.pop(psid)
                row.hide()
                row.setParent(None)
                row.deleteLater()
        for item in items:
            row = self._rows.get(item.problem_set_id)
            if row is None:
                row = _SetProgressRow(item, self)
                row.clicked.connect(self.set_clicked.emit)
                self.rows_box.addWidget(row)
                self._rows[item.problem_set_id] = row
                row.show()
            else:
                row.update_item(item)

    def apply_theme(self) -> None:
        super().apply_theme()
        pal = palette()
        self.title_label.setStyleSheet(f"color: {pal.text}; background: transparent;")
        self.overall_label.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")
        for row in self._rows.values():
            row.apply_theme()


class _QueueCard(Card):
    """Shows live batch progress or an idle hint."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, padding=SPACE_LG)
        layout = self.layout_
        layout.setSpacing(SPACE_SM)
        head = QHBoxLayout()
        self.title_label = QLabel("运行队列", self)
        self.title_label.setFont(QFont(FONT_UI, 10, QFont.Weight.DemiBold))
        self.count_label = QLabel("空闲", self)
        self.count_label.setFont(QFont(FONT_UI, 8))
        head.addWidget(self.title_label)
        head.addStretch(1)
        head.addWidget(self.count_label)
        layout.addLayout(head)

        self.progress = QProgressBar(self)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        layout.addWidget(self.progress)

        self.empty_label = QLabel("没有正在运行的任务", self)
        self.empty_label.setFont(QFont(FONT_UI, 9))
        layout.addWidget(self.empty_label)

        self.view_button = FlatButton("查看队列", "ghost", parent=self)
        self.view_button.setVisible(False)
        layout.addWidget(self.view_button, 0, Qt.AlignmentFlag.AlignLeft)

    def apply_theme(self) -> None:
        super().apply_theme()
        pal = palette()
        self.title_label.setStyleSheet(f"color: {pal.text}; background: transparent;")
        self.count_label.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")
        self.empty_label.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")
        self.progress.setStyleSheet(
            f"QProgressBar {{ background: {pal.surface_alt}; border: none; border-radius: 3px; }}"
            f"QProgressBar::chunk {{ background: {pal.accent}; border-radius: 3px; }}"
        )


class OverviewInterface(QWidget):
    def __init__(
        self,
        settings: Settings,
        session: SessionKeeper,
        client: PtaClient | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("overviewInterface")
        self.settings = settings
        self.session = session
        self.client = client
        self._recent: list[dict] = []
        self._resume_target = ""

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll = PageScroll(self)
        outer.addWidget(self.scroll)

        content = self.scroll._content
        layout = self.scroll.content_layout
        layout.setContentsMargins(SPACE_LG + 8, SPACE_LG, SPACE_LG + 8, SPACE_LG)
        layout.setSpacing(SPACE_MD)

        self.header = PageHeader("工作台", "今天继续完成未做完的题目")
        layout.addWidget(self.header)

        # Metrics row (current set)
        metrics = QHBoxLayout()
        metrics.setSpacing(SPACE_SM)
        self.metric_accepted = MetricTile("已通过", "0", "", content)
        self.metric_attempted = MetricTile("已尝试", "0", "", content)
        self.metric_wrong = MetricTile("错题待修", "0", "", content)
        self.metric_submissions = MetricTile("今日提交", "0", "", content)
        for tile in (
            self.metric_accepted, self.metric_attempted, self.metric_wrong, self.metric_submissions
        ):
            metrics.addWidget(tile, 1)
        layout.addLayout(metrics)

        # Two column body
        columns = QHBoxLayout()
        columns.setSpacing(SPACE_MD)

        left_col = QVBoxLayout()
        left_col.setSpacing(SPACE_MD)
        self.continue_card = _ContinueCard(content)
        self.continue_card.resume_button.clicked.connect(self._resume)
        left_col.addWidget(self.continue_card)

        self.sets_card = _SetsCard(content)
        self.sets_card.set_clicked.connect(self._open_set)
        left_col.addWidget(self.sets_card)

        self.queue_card = _QueueCard(content)
        self.queue_card.view_button.clicked.connect(self._open_queue)
        left_col.addWidget(self.queue_card)
        left_col.addStretch(1)
        columns.addLayout(left_col, 5)

        right_col = QVBoxLayout()
        right_col.setSpacing(SPACE_MD)
        recent = Card(content, padding=SPACE_LG)
        recent_layout = recent.layout_
        recent_layout.setSpacing(SPACE_SM)
        recent_head = QHBoxLayout()
        self.recent_title = QLabel("最近判题", recent)
        self.recent_title.setFont(QFont(FONT_UI, 10, QFont.Weight.DemiBold))
        recent_head.addWidget(self.recent_title)
        recent_head.addStretch(1)
        self.recent_hint = QLabel("", recent)
        self.recent_hint.setFont(QFont(FONT_UI, 8))
        recent_head.addWidget(self.recent_hint)
        recent_layout.addLayout(recent_head)
        self.recent_box = QVBoxLayout()
        self.recent_box.setSpacing(SPACE_XS)
        recent_layout.addLayout(self.recent_box)
        self.recent_empty = EmptyState("还没有判题记录", "去题库选一道题开始吧", "", recent)
        recent_layout.addWidget(self.recent_empty)
        right_col.addWidget(recent)
        right_col.addStretch(1)

        columns.addLayout(right_col, 4)
        layout.addLayout(columns)
        layout.addStretch(1)
        self._content = content

        bus.session_changed.connect(lambda _ok: self.reload())
        bus.progress_changed.connect(self.reload)
        bus.problem_sets_loaded.connect(lambda _sets: self.reload())
        theme_signals.changed.connect(self._apply_theme)
        self._apply_theme()
        self.reload()

    # ----------------------------------------------------------------- theme
    def _apply_theme(self) -> None:
        pal = palette()
        from app.ui.theme.theme_manager import _SCROLLBAR_QSS as _SCROLL_QSS

        self.scroll.apply_theme()
        self.scroll.setStyleSheet(self.scroll.styleSheet() + _SCROLL_QSS)
        self._content.setStyleSheet("background: transparent;")
        self.header.apply_theme()
        self.continue_card.apply_theme()
        self.sets_card.apply_theme()
        self.queue_card.apply_theme()
        for tile in (
            self.metric_accepted, self.metric_attempted, self.metric_wrong, self.metric_submissions
        ):
            tile.apply_theme()
        self.recent_empty.apply_theme()
        self.recent_title.setStyleSheet(f"color: {pal.text}; background: transparent;")
        self.recent_hint.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")
        for card in self._content.findChildren(Card):
            card.apply_theme()
        self._rebuild_recent_rows()

    # ------------------------------------------------------------------ data
    def reload(self) -> None:
        with connect() as conn:
            sets = [dict(r) for r in conn.execute(
                "SELECT id, title, exam_id FROM problem_sets ORDER BY cached_at DESC"
            ).fetchall()]
            submissions = [dict(r) for r in conn.execute(
                "SELECT id, problem_set_problem_id, problem_type, status, score, created_at "
                "FROM submissions ORDER BY created_at DESC, rowid DESC LIMIT 60"
            ).fetchall()]
            total_submissions = conn.execute("SELECT COUNT(*) FROM submissions").fetchone()[0]

        info_map = load_problem_info_map()
        progress_items = load_set_progress(info_map)
        overall = overall_progress(progress_items)
        current_set = sets[0] if sets else None

        problems: list[Problem] = []
        if current_set:
            problems = PtaClient.load_cached_problems(current_set["id"])

        current_progress = next(
            (p for p in progress_items if current_set and p.problem_set_id == current_set["id"]),
            None,
        )
        accepted = current_progress.accepted if current_progress else 0
        attempted = current_progress.attempted if current_progress else 0
        wrong = current_progress.wrong if current_progress else 0
        today = datetime.now().strftime("%Y-%m-%d")
        today_count = sum(1 for r in submissions if str(r.get("created_at") or "").startswith(today))

        self.metric_accepted.set_value(
            str(overall.accepted), f"全部 {overall.total} 题 · 当前集 {accepted}"
        )
        self.metric_attempted.set_value(str(overall.attempted), f"当前集 {attempted}")
        self.metric_wrong.set_value(str(overall.wrong), f"当前集 {wrong}")
        self.metric_submissions.set_value(str(today_count), f"累计 {total_submissions}")

        self._fill_continue(current_set, problems, info_map, current_progress)
        self.sets_card.set_data(progress_items, overall)
        self._fill_recent(submissions)
        self._fill_queue()
        self._fill_status()

    def _fill_continue(self, current_set, problems, info_map, progress: SetProgress | None) -> None:
        card = self.continue_card
        if not current_set:
            card.title_label.setText("尚未拉取题目集")
            card.progress_text.setText("登录后会自动拉取你的题目集")
            card.progress.setValue(0)
            card.next_label.setText("")
            card.status_pill.set_kind("unattempted", "未开始")
            card.resume_button.setEnabled(False)
            self._resume_target = ""
            return
        total = progress.total if progress else len(problems)
        accepted = progress.accepted if progress else 0
        attempted = progress.attempted if progress else 0
        card.title_label.setText(current_set["title"] or current_set["id"])
        percent = int(progress.percent * 100) if progress else 0
        card.progress.setValue(percent)
        card.progress_text.setText(f"已通过 {accepted} / {total} 题 · {percent}%")
        if total and accepted >= total:
            card.status_pill.set_kind("accepted", "全部通过")
        elif attempted:
            card.status_pill.set_kind("not_full", "进行中")
        else:
            card.status_pill.set_kind("unattempted", "未开始")
        target = self._next_problem(problems, info_map)
        self._resume_target = target.id if target else ""
        if target is not None:
            card.next_label.setText(f"下一题：{target.title[:34]}")
            card.resume_button.setText("继续未完成" if attempted else "开始做题")
            card.resume_button.setEnabled(True)
        else:
            card.next_label.setText("这个题目集已全部通过，可以去记录页查看统计")
            card.resume_button.setText("查看记录")
            card.resume_button.setEnabled(True)

    @staticmethod
    def _next_problem(problems: list[Problem], info_map) -> Problem | None:
        for problem in problems:
            info = info_map.get(problem.id)
            if info is None or info.submit_count == 0:
                return problem
        for problem in problems:
            if classify(problem, info_map.get(problem.id)) != "accepted":
                return problem
        return None

    def _fill_recent(self, submissions: list[dict]) -> None:
        self._recent = submissions[:5]
        self.recent_hint.setText(f"最近 {len(self._recent)} 条" if self._recent else "")
        self._rebuild_recent_rows()

    def _rebuild_recent_rows(self) -> None:
        while self.recent_box.count():
            item = self.recent_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self.recent_empty.setVisible(not self._recent)
        for record in self._recent:
            self.recent_box.addWidget(self._recent_row(record))

    def _recent_row(self, record: dict) -> QWidget:
        pal = palette()
        row = QFrame(self._content)
        row.setObjectName("recentRow")
        row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(SPACE_SM, 6, SPACE_SM, 6)
        layout.setSpacing(SPACE_SM)

        title = self._problem_title(str(record.get("problem_set_problem_id") or ""))
        title_label = QLabel(title[:28], row)
        title_label.setFont(QFont(FONT_UI, 9))
        title_label.setStyleSheet(f"color: {pal.text}; background: transparent;")
        status = str(record.get("status") or "")
        label, fg, bg = self._status_style(status)
        pill = QLabel(label, row)
        pill.setFont(QFont(FONT_UI, 8, QFont.Weight.DemiBold))
        pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pill.setFixedHeight(20)
        pill.setStyleSheet(
            f"color: {fg}; background: {bg}; border-radius: 10px; padding: 0 8px;"
        )
        time_label = QLabel(self._relative_time(str(record.get("created_at") or "")), row)
        time_label.setFont(QFont(FONT_MONO, 8))
        time_label.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")
        layout.addWidget(title_label, 1)
        layout.addWidget(pill)
        layout.addWidget(time_label)
        row.setStyleSheet(
            f"QFrame#recentRow {{ background: transparent; border: none; "
            f"border-top: 1px solid {pal.border}; }}"
        )
        return row

    @staticmethod
    def _status_style(status: str) -> tuple[str, str, str]:
        pal = palette()
        mapping = {
            "ACCEPTED": ("通过", pal.success, pal.success_soft),
            "WRONG_ANSWER": ("答案错误", pal.danger, pal.danger_soft),
            "RUNTIME_ERROR": ("运行错误", pal.danger, pal.danger_soft),
            "COMPILE_ERROR": ("编译错误", pal.danger, pal.danger_soft),
            "TIME_LIMIT_EXCEEDED": ("超时", pal.warning, pal.warning_soft),
            "PARTIAL_SOLVED": ("部分得分", pal.warning, pal.warning_soft),
            "PRESENTATION_ERROR": ("格式错误", pal.danger, pal.danger_soft),
            "OUTPUT_LIMIT_EXCEEDED": ("输出超限", pal.warning, pal.warning_soft),
            "NON_ZERO_EXIT_CODE": ("非零退出", pal.danger, pal.danger_soft),
            "SUBMITTED": ("已提交", pal.accent, pal.accent_soft),
            "SAVED": ("已保存", pal.accent, pal.accent_soft),
        }
        return mapping.get(status, (status or "—", pal.text_secondary, pal.surface_alt))

    def _problem_title(self, problem_id: str) -> str:
        if not problem_id:
            return "（未知题目）"
        with connect() as conn:
            row = conn.execute("SELECT title FROM problems WHERE id=?", (problem_id,)).fetchone()
        return (row["title"] if row and row["title"] else problem_id)

    @staticmethod
    def _relative_time(text: str) -> str:
        try:
            stamp = datetime.strptime(text[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return text[:10]
        delta = datetime.now() - stamp
        if delta < timedelta(minutes=1):
            return "刚刚"
        if delta < timedelta(hours=1):
            return f"{delta.seconds // 60} 分钟前"
        if delta < timedelta(days=1):
            return f"{delta.seconds // 3600} 小时前"
        return stamp.strftime("%m-%d %H:%M")

    def _fill_queue(self) -> None:
        card = self.queue_card
        window = self.window()
        coordinator = getattr(window, "coordinator", None)
        if coordinator is None:
            card.count_label.setText("空闲")
            card.empty_label.setVisible(True)
            card.view_button.setVisible(False)
            return
        queue = coordinator.queue
        entries = queue.entries()
        finished, total, running = queue.counts()
        active = queue.active()
        card.progress.setRange(0, max(1, total))
        card.progress.setValue(finished)
        if not entries:
            card.count_label.setText("空闲")
            card.empty_label.setVisible(True)
            card.view_button.setVisible(False)
            return
        card.empty_label.setVisible(False)
        card.view_button.setVisible(True)
        card.count_label.setText(
            f"运行中 {running} · 已完成 {finished}/{total}" if active
            else f"已结束 · {finished}/{total}"
        )

    def _fill_status(self) -> None:
        has_key = bool(SecretStore().get("api_key"))
        logged_in = bool(self.session.cookies)
        parts = []
        if logged_in:
            parts.append("已登录 PTA")
        else:
            parts.append("未登录 PTA")
        parts.append("模型就绪" if has_key else "待配置 API Key")
        self.header.set_subtitle(" · ".join(parts))

    # --------------------------------------------------------------- actions
    def _resume(self) -> None:
        window = self.window()
        if self._resume_target:
            window.switchTo(window.solver_interface)
            solver = window.solver_interface
            if self._resume_target in solver._rows:
                solver._select_problem(self._resume_target)
        else:
            window.switchTo(window.history_interface)

    def _open_set(self, problem_set_id: str) -> None:
        window = self.window()
        solver = window.solver_interface
        window.switchTo(solver)
        index = solver.set_combo.findData(problem_set_id)
        if index >= 0 and index != solver.set_combo.currentIndex():
            solver.set_combo.setCurrentIndex(index)

    def _open_queue(self) -> None:
        window = self.window()
        window.switchTo(window.solver_interface)
        solver = window.solver_interface
        if not solver._queue_expanded:
            solver._toggle_queue_drawer()

"""记录页：判题历史 / 统计看板 / 运行日志。"""

from __future__ import annotations

import html
import json
from datetime import datetime, timedelta
from pathlib import Path

from PyQt6.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import LineEdit

from app.core.events import bus
from app.core.export import export_submissions_csv, export_wrong_book_markdown
from app.core.pta.sync import load_all_progress
from app.infra.config import data_dir
from app.infra.db import connect
from app.infra.logger import logger
from app.ui.theme.theme_manager import theme_signals
from app.ui.theme.tokens import (
    FONT_MONO,
    FONT_MONO_STACK,
    FONT_UI,
    RADIUS_MD,
    palette,
    scrollbar_qss,
)
from app.ui.widgets.components import (
    Card,
    ElideLabel,
    EmptyState,
    FlatButton,
    MetricTile,
    PageHeader,
    PageScroll,
    ProgressBar,
    SegmentedControl,
    StatusPill,
    clear_layout,
    refresh_children,
    style_label,
)
from app.ui.widgets.toast import toast

_STATUS_PILL: dict[str, tuple[str, str, str]] = {
    "ACCEPTED": ("accepted", "已通过", "通过"),
    "WRONG_ANSWER": ("wrong", "未通过", "答案错误"),
    "COMPILE_ERROR": ("wrong", "编译错误", "编译错误"),
    "RUNTIME_ERROR": ("wrong", "运行错误", "运行错误"),
    "TIME_LIMIT_EXCEEDED": ("wrong", "超时", "超时"),
    "MEMORY_LIMIT_EXCEEDED": ("wrong", "内存超限", "内存超限"),
    "PARTIAL_ACCEPTED": ("starred", "部分得分", "部分通过"),
    "PRESENTATION_ERROR": ("starred", "格式错误", "格式错误"),
    "JUDGING": ("accent", "判题中", "判题中"),
    "SUBMITTED": ("accent", "已提交", "已提交"),
}
_NOT_JUDGED = ("", "JUDGING", "WAITING", "PENDING", "QUEUED", "SUBMITTED", "SAVED")


def _pill_for(status: str) -> tuple[str, str, str]:
    text = (status or "").upper()
    return _STATUS_PILL.get(text, ("unanswered", text[:6] or "已提交", text or "已提交"))


def _fmt_memory(num_bytes: int | None) -> str:
    value = int(num_bytes or 0)
    if value <= 0:
        return "—"
    if value >= 1024 * 1024:
        return f"{value / 1024 / 1024:.1f} MB"
    return f"{value / 1024:.0f} KB"


def _fmt_time(seconds: float | None) -> str:
    value = float(seconds or 0)
    return f"{value * 1000:.0f} ms" if value > 0 else "—"


class _HistoryRow(QWidget):
    clicked = pyqtSignal(dict)

    def __init__(self, record: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.record = record
        self._hover = False
        self.setFixedHeight(42)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 16, 0)
        layout.setSpacing(10)

        self.time_label = QLabel(self._time_text(record))
        self.time_label.setFixedWidth(122)
        title_text = (record.get("ptitle") or "").strip() or "（题目已不在缓存中）"
        label_text = (record.get("plabel") or "").strip()
        self.title_label = ElideLabel(f"{label_text}  {title_text}".strip())
        kind, pill_text, _ = _pill_for(str(record.get("status") or ""))
        self.pill = StatusPill(pill_text, kind)
        self.pill.setFixedHeight(20)
        pill_wrap = QWidget()
        wrap_layout = QHBoxLayout(pill_wrap)
        wrap_layout.setContentsMargins(0, 0, 0, 0)
        wrap_layout.setSpacing(0)
        wrap_layout.addWidget(self.pill)
        pill_wrap.setFixedWidth(88)
        score = record.get("score")
        self.score_label = QLabel(f"{score:g}" if score is not None else "—")
        self.score_label.setFixedWidth(56)
        self.score_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.compiler_label = QLabel(self._compiler_text(record))
        self.compiler_label.setFixedWidth(102)
        self.time_cost = QLabel(_fmt_time(record.get("time_sec")))
        self.time_cost.setFixedWidth(64)
        self.time_cost.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        layout.addWidget(self.time_label)
        layout.addWidget(self.title_label, 1)
        layout.addWidget(pill_wrap)
        layout.addWidget(self.score_label)
        layout.addWidget(self.compiler_label)
        layout.addWidget(self.time_cost)
        self.apply_theme()

    @staticmethod
    def _time_text(record: dict) -> str:
        text = str(record.get("submitted_at") or "")
        return text[5:16] if len(text) >= 16 else text

    @staticmethod
    def _compiler_text(record: dict) -> str:
        code = str(record.get("compiler") or "").strip()
        if not code:
            return "—"
        from app.core.pta.compilers import label as compiler_label

        return compiler_label(code).split(" (")[0]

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
            self.clicked.emit(self.record)
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        pal = palette()
        painter = QPainter(self)
        if self._hover:
            painter.fillRect(self.rect(), QColor(pal.hover))
        painter.setPen(QColor(pal.border))
        painter.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        painter.end()

    def apply_theme(self) -> None:
        pal = palette()
        style_label(self.time_label, color=pal.text_secondary, size=12)
        style_label(self.title_label, color=pal.text, size=13)
        style_label(self.score_label, color=pal.text, size=13, weight=600)
        style_label(self.compiler_label, color=pal.text_secondary, size=12)
        style_label(self.time_cost, color=pal.text_secondary, size=12)
        self.pill.apply_theme()
        self.update()


class _BarChart(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._data: list[tuple[str, int]] = []
        self.setMinimumHeight(164)
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(), self.sizePolicy().verticalPolicy())

    def set_data(self, data: list[tuple[str, int]]) -> None:
        self._data = list(data)
        self.update()

    def apply_theme(self) -> None:
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        pal = palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        width, height = float(self.width()), float(self.height())
        if not self._data:
            painter.setPen(QColor(pal.text_tertiary))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "暂无提交数据")
            painter.end()
            return
        bottom = height - 22.0
        top = 20.0
        max_value = max([value for _, value in self._data] + [1])
        slot = width / len(self._data)
        bar_width = min(34.0, slot * 0.5)
        value_font = QFont(FONT_UI)
        value_font.setPixelSize(11)
        label_font = QFont(FONT_UI)
        label_font.setPixelSize(11)
        for index, (label, value) in enumerate(self._data):
            center = slot * index + slot / 2.0
            bar_height = (bottom - top) * (value / max_value)
            rect = QRectF(center - bar_width / 2.0, bottom - bar_height, bar_width, bar_height)
            radius = min(5.0, bar_height / 2.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(pal.accent))
            painter.drawRoundedRect(rect, radius, radius)
            painter.setFont(value_font)
            painter.setPen(QColor(pal.text_secondary))
            painter.drawText(
                QRectF(slot * index, top - 18.0, slot, 16.0),
                int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom),
                str(value),
            )
            painter.setFont(label_font)
            painter.setPen(QColor(pal.text_tertiary))
            painter.drawText(
                QRectF(slot * index, bottom + 4.0, slot, 16.0),
                int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                label,
            )
        painter.end()


class _DetailDialog(QDialog):
    def __init__(self, record: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("判题详情")
        self.resize(660, 540)
        pal = palette()
        self.setStyleSheet(f"QDialog {{ background: {pal.surface}; }}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(9)

        title_text = f"{record.get('plabel') or ''} {record.get('ptitle') or '判题详情'}".strip()
        title = QLabel(title_text, self)
        style_label(title, color=pal.text, size=15, weight=700)
        layout.addWidget(title)

        _, pill_text, _ = _pill_for(str(record.get("status") or ""))
        score = record.get("score")
        meta_text = " · ".join(part for part in (
            pill_text,
            f"{score:g} 分" if score is not None else "",
            _HistoryRow._compiler_text(record) if record.get("compiler") else "",
            _fmt_time(record.get("time_sec")) if record.get("time_sec") else "",
            _fmt_memory(record.get("memory_bytes")) if record.get("memory_bytes") else "",
            str(record.get("submitted_at") or "")[:19],
        ) if part)
        meta = QLabel(meta_text, self)
        style_label(meta, color=pal.text_secondary, size=12)
        layout.addWidget(meta)

        browser = QTextBrowser(self)
        browser.setFrameShape(QFrame.Shape.NoFrame)
        browser.setOpenLinks(False)
        browser.setStyleSheet(
            f"QTextBrowser {{ background: {pal.surface_alt}; color: {pal.text}; "
            f"border: 1px solid {pal.border}; border-radius: {RADIUS_MD}px; padding: 10px 12px; }}"
            + scrollbar_qss()
        )
        browser.setHtml(self._detail_html(record, pal))
        layout.addWidget(browser, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        close_button = FlatButton("关闭", "secondary", self)
        close_button.clicked.connect(self.accept)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

    @staticmethod
    def _detail_html(record: dict, pal) -> str:
        mono = f"font-family:{FONT_MONO_STACK};"
        try:
            detail = json.loads(record.get("detail_json") or "{}")
        except ValueError:
            detail = {}
        if not isinstance(detail, dict):
            detail = {}
        blocks: list[str] = []
        compile_info = detail.get("compile") if isinstance(detail.get("compile"), dict) else {}
        if compile_info and not compile_info.get("success", True):
            log = html.escape(str(compile_info.get("log") or compile_info.get("error") or ""))
            blocks.append(
                f'<div style="font-size:12px; font-weight:700; color:{pal.danger};">编译输出</div>'
                f'<pre style="margin:4px 0 10px; background:{pal.code_bg}; {mono} font-size:12px; '
                f'white-space:pre-wrap;">{log}</pre>'
            )
        for index, case in enumerate(detail.get("cases") or []):
            if not isinstance(case, dict):
                continue
            status = str(case.get("result") or "")
            _, _, word = _pill_for(status)
            tone = pal.success if status in ("ACCEPTED", "AC") else pal.danger
            time_text = _fmt_time(case.get("time_sec"))
            blocks.append(
                f'<div style="font-size:12px; margin-top:6px; color:{pal.text_secondary};">'
                f'用例 {index + 1} · <b style="color:{tone};">{html.escape(word)}</b>'
                + (f" · {time_text}" if time_text != "—" else "") + "</div>"
            )
            if case.get("shown") and case.get("stdout"):
                stdout = html.escape(str(case.get("stdout")))
                blocks.append(
                    f'<pre style="margin:4px 0 8px; background:{pal.code_bg}; {mono} font-size:12px; '
                    f'white-space:pre-wrap;">{stdout}</pre>'
                )
            err = case.get("error") or case.get("stderr")
            if err:
                blocks.append(
                    f'<pre style="margin:4px 0 8px; background:{pal.code_bg}; {mono} font-size:12px; '
                    f'color:{pal.danger}; white-space:pre-wrap;">{html.escape(str(err))}</pre>'
                )
        if not blocks:
            blocks.append(
                f'<div style="font-size:12px; color:{pal.text_tertiary};">'
                "该记录没有用例明细（官方历史记录仅包含状态与得分）。</div>"
            )
        return f'<div style="font-size:12px; color:{pal.text};">{"".join(blocks)}</div>'


class RecordsPage(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tab = "history"
        self._records: list[dict] = []
        self._log_loaded = False
        self._log_level = "ALL"
        self._log_keyword = ""
        self._log_lines: list[str] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 20)
        outer.setSpacing(14)

        self.header = PageHeader("记录", "判题历史、统计与运行日志")
        self.sync_button = FlatButton("同步官方记录", "secondary")
        self.export_button = FlatButton("导出数据", "secondary")
        self.refresh_button = FlatButton("刷新", "secondary")
        self.sync_button.clicked.connect(self._on_sync)
        self.export_button.clicked.connect(self._on_export_menu)
        self.refresh_button.clicked.connect(self.reload)
        self.header.add_action(self.sync_button)
        self.header.add_action(self.export_button)
        self.header.add_action(self.refresh_button)
        outer.addWidget(self.header)

        self.tabs = SegmentedControl(self)
        self.tabs.add_item("history", "判题历史")
        self.tabs.add_item("stats", "统计")
        self.tabs.add_item("logs", "运行日志")
        self.tabs.changed.connect(self.show_page)
        outer.addWidget(self.tabs)

        self.stack = QStackedWidget(self)
        outer.addWidget(self.stack, 1)

        self._history_page = self._build_history()
        self._stats_page = self._build_stats()
        self._logs_page = self._build_logs()
        self.stack.addWidget(self._history_page)
        self.stack.addWidget(self._stats_page)
        self.stack.addWidget(self._logs_page)

        bus.progress_changed.connect(self.reload)
        bus.problem_sets_loaded.connect(lambda _sets: self.reload())
        bus.log_emitted.connect(self._on_log_line)
        theme_signals.changed.connect(self._apply_theme)

        self.show_page("history")
        self._apply_theme()
        self.reload()

    # ------------------------------------------------------------------ build
    def _build_history(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.history_card = Card(padding=0)
        card = self.history_card
        card.setObjectName("historyCard")

        head = QWidget(card)
        head.setObjectName("historyHead")
        head.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        head.setFixedHeight(38)
        head_layout = QHBoxLayout(head)
        head_layout.setContentsMargins(16, 0, 16, 0)
        head_layout.setSpacing(10)
        self._head_labels: list[QLabel] = []
        specs = [("时间", 122, Qt.AlignmentFlag.AlignLeft), ("题目", 0, Qt.AlignmentFlag.AlignLeft),
                 ("状态", 88, Qt.AlignmentFlag.AlignLeft), ("得分", 56, Qt.AlignmentFlag.AlignRight),
                 ("编译器", 102, Qt.AlignmentFlag.AlignLeft), ("耗时", 64, Qt.AlignmentFlag.AlignRight)]
        for text, width, align in specs:
            label = QLabel(text, head)
            label.setAlignment(align | Qt.AlignmentFlag.AlignVCenter)
            if width:
                label.setFixedWidth(width)
            self._head_labels.append(label)
            head_layout.addWidget(label, 0 if width else 1)
        self.history_head = head
        card.body.addWidget(head)

        self.history_scroll = PageScroll(card, margins=(0, 0, 0, 0), spacing=0, surface=True)
        self.history_body = self.history_scroll.body
        self.history_body.addStretch(1)
        card.body.addWidget(self.history_scroll, 1)

        self.history_foot = QLabel("", card)
        self.history_foot.setFixedHeight(34)
        self.history_foot.setContentsMargins(16, 0, 16, 0)
        card.body.addWidget(self.history_foot)

        layout.addWidget(card)
        return page

    def _build_stats(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.stats_scroll = PageScroll(page, margins=(0, 0, 0, 0), spacing=14)
        body = self.stats_scroll.body

        metrics = QHBoxLayout()
        metrics.setSpacing(14)
        self.tile_submissions = MetricTile("总提交", "—", "全部题目集累计")
        self.tile_accepted = MetricTile("通过提交", "—", "判定为 ACCEPTED 的提交数")
        self.tile_rate = MetricTile("通过率", "—", "按已判提交计算")
        self.tile_avg = MetricTile("平均分", "—", "按已判提交计算")
        for tile in (self.tile_submissions, self.tile_accepted, self.tile_rate, self.tile_avg):
            metrics.addWidget(tile, 1)
        body.addLayout(metrics)

        cols = QHBoxLayout()
        cols.setSpacing(14)

        self.sets_card = Card(padding=16)
        sets_layout = self.sets_card.body
        sets_layout.setSpacing(10)
        sets_head = QHBoxLayout()
        self.sets_eyebrow = QLabel("题目集完成度", self.sets_card)
        self.sets_count_pill = StatusPill("0 个", "unanswered", self.sets_card)
        sets_head.addWidget(self.sets_eyebrow)
        sets_head.addStretch(1)
        sets_head.addWidget(self.sets_count_pill)
        sets_layout.addLayout(sets_head)
        self.sets_box = QVBoxLayout()
        self.sets_box.setSpacing(2)
        sets_layout.addLayout(self.sets_box)
        sets_layout.addStretch(1)

        self.days_card = Card(padding=16)
        days_layout = self.days_card.body
        days_layout.setSpacing(6)
        days_head = QHBoxLayout()
        self.days_eyebrow = QLabel("最近 7 天提交", self.days_card)
        self.days_range = QLabel("", self.days_card)
        days_head.addWidget(self.days_eyebrow)
        days_head.addStretch(1)
        days_head.addWidget(self.days_range)
        days_layout.addLayout(days_head)
        self.chart = _BarChart(self.days_card)
        days_layout.addWidget(self.chart, 1)

        cols.addWidget(self.sets_card, 55)
        cols.addWidget(self.days_card, 45)
        body.addLayout(cols)
        body.addStretch(1)
        layout.addWidget(self.stats_scroll)
        return page

    def _build_logs(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.logs_card = Card(padding=14)
        controls = QHBoxLayout(self.logs_card)
        controls.setSpacing(8)
        self.log_level_seg = SegmentedControl(self.logs_card)
        for key, text in (("ALL", "全部"), ("INFO", "信息"), ("WARNING", "警告"), ("ERROR", "错误")):
            self.log_level_seg.add_item(key, text)
        self.log_level_seg.set_current("ALL", emit=False)
        self.log_level_seg.changed.connect(self._on_log_level_changed)
        self.log_search = LineEdit(self.logs_card)
        self.log_search.setPlaceholderText("筛选日志关键字")
        self.log_search.setFixedHeight(30)
        self.log_search.setFixedWidth(220)
        self.log_search.textChanged.connect(self._on_log_keyword_changed)
        self.log_copy_button = FlatButton("复制日志", "ghost", self.logs_card, small=True)
        self.log_copy_button.clicked.connect(self._on_copy_logs)
        controls.addWidget(self.log_level_seg)
        controls.addWidget(self.log_search)
        controls.addStretch(1)
        controls.addWidget(self.log_copy_button)
        self.logs_card.body.addLayout(controls)

        self.logs_stack = QStackedWidget(self.logs_card)
        self.logs_stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")
        self.log_view = QPlainTextEdit(self.logs_stack)
        self.log_view.setReadOnly(True)
        self.log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log_view.setFont(QFont(FONT_MONO, 9))
        self.logs_empty = EmptyState(
            "暂无运行日志",
            "应用运行时的同步、解题与判题诊断信息会实时显示在这里。",
            parent=self.logs_stack,
            icon="terminal",
        )
        self.logs_stack.addWidget(self.log_view)
        self.logs_stack.addWidget(self.logs_empty)
        self.logs_stack.setCurrentWidget(self.logs_empty)
        self.logs_card.body.addWidget(self.logs_stack)
        layout.addWidget(self.logs_card)
        return page

    # ----------------------------------------------------------------- wiring
    def _on_sync(self) -> None:
        window = self.window()
        session = getattr(window, "session", None)
        if session is not None and not getattr(session, "cookie_records", None):
            login = getattr(window, "_start_login", None)
            if callable(login):
                login()
            toast(self, "info", "需要登录", "请在弹出的登录窗口完成 PTA 登录后同步官方记录")
            return
        starter = getattr(window, "_on_sync_clicked", None)
        if not callable(starter):
            starter = getattr(window, "start_sync", None)
        if callable(starter):
            starter()
            toast(self, "info", "开始同步", "正在从 PTA 同步官方提交记录与做题状态")

    # ----------------------------------------------------------------- exports
    @staticmethod
    def _export_dir() -> Path:
        documents = Path.home() / "Documents"
        return documents if documents.is_dir() else Path.home()

    def _on_export_menu(self) -> None:
        pal = palette()
        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu {{ background: {pal.surface}; color: {pal.text}; border: 1px solid {pal.border}; "
            "border-radius: 8px; padding: 6px; }"
            f"QMenu::item {{ padding: 6px 18px; border-radius: 5px; font-size: 12px; }}"
            f"QMenu::item:selected {{ background: {pal.hover}; }}"
        )
        menu.addAction("导出判题历史（CSV）", self._export_history_csv)
        menu.addAction("导出错题本（Markdown）", self._export_wrong_book)
        menu.exec(self.export_button.mapToGlobal(self.export_button.rect().bottomLeft()))

    def _save_export_path(self, title: str, default_name: str, file_filter: str, suffix: str) -> str:
        start = str(self._export_dir() / default_name)
        path, _selected = QFileDialog.getSaveFileName(self, title, start, file_filter)
        if not path:
            return ""
        if not path.lower().endswith(suffix):
            path += suffix
        return path

    def _export_history_csv(self) -> None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        path = self._save_export_path(
            "导出判题记录", f"pta-submissions-{stamp}.csv", "CSV 文件 (*.csv)", ".csv"
        )
        if not path:
            return
        try:
            count = export_submissions_csv(path)
        except Exception as exc:  # noqa: BLE001 - a disk error should stay readable
            logger.exception("导出判题记录失败")
            toast(self, "warning", "导出失败", str(exc))
            return
        toast(self, "success", "判题记录已导出", f"已导出 {count} 条记录到 {Path(path).name}（可用 Excel 打开）")

    def _export_wrong_book(self) -> None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        path = self._save_export_path(
            "导出错题本", f"pta-wrong-book-{stamp}.md", "Markdown 文件 (*.md)", ".md"
        )
        if not path:
            return
        try:
            count = export_wrong_book_markdown(path)
        except Exception as exc:  # noqa: BLE001
            logger.exception("导出错题本失败")
            toast(self, "warning", "导出失败", str(exc))
            return
        if count:
            toast(self, "success", "错题本已导出", f"已整理 {count} 道未通过题目到 {Path(path).name}")
        else:
            toast(self, "info", "没有未通过题目", f"已生成空错题本 {Path(path).name}，可在题库筛选「未通过」查看状态")

    def _log_matches(self, line: str) -> bool:
        if self._log_level != "ALL" and f"| {self._log_level:<7} |" not in line:
            return False
        if self._log_keyword and self._log_keyword not in line.lower():
            return False
        return True

    def _render_logs(self) -> None:
        lines = [line for line in self._log_lines if self._log_matches(line)]
        self.log_view.setPlainText("\n".join(lines))
        self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())
        self.logs_stack.setCurrentWidget(self.log_view if lines else self.logs_empty)

    def _on_log_level_changed(self, key: str) -> None:
        self._log_level = key
        self._render_logs()

    def _on_log_keyword_changed(self, text: str) -> None:
        self._log_keyword = (text or "").strip().lower()
        self._render_logs()

    def _on_copy_logs(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is None:
            return
        clipboard.setText(self.log_view.toPlainText())
        toast(self, "success", "已复制", "当前筛选后的日志已复制到剪贴板")

    def _on_log_line(self, _level: str, message: str) -> None:
        if self._tab != "logs":
            return
        self._log_lines.append(message)
        self._log_lines = self._log_lines[-400:]
        if self._log_matches(message):
            if self.logs_stack.currentWidget() is not self.log_view:
                self.logs_stack.setCurrentWidget(self.log_view)
            self.log_view.appendPlainText(message)
            self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())

    def show_page(self, key: str) -> None:
        mapping = {"history": 0, "stats": 1, "logs": 2}
        index = mapping.get(key, 0)
        self._tab = key
        self.tabs.set_current(key)
        self.stack.setCurrentIndex(index)
        if key == "logs":
            self._load_logs()
        elif key == "stats":
            # Rows are laid out against the visible page width; rebuild after showing.
            QTimer.singleShot(0, self.reload)

    # ------------------------------------------------------------------ theme
    def _apply_theme(self) -> None:
        pal = palette()
        self.header.apply_theme()
        self.history_head.setStyleSheet(
            f"QWidget#historyHead {{ background: {pal.surface_alt}; border-bottom: 1px solid {pal.border}; "
            "border-top-left-radius: 10px; border-top-right-radius: 10px; }}"
        )
        for label in self._head_labels:
            style_label(label, color=pal.text_tertiary, size=11)
        style_label(self.history_foot, color=pal.text_tertiary, size=11)
        style_label(self.sets_eyebrow, color=pal.text_secondary, size=12, weight=600)
        style_label(self.days_eyebrow, color=pal.text_secondary, size=12, weight=600)
        style_label(self.days_range, color=pal.text_tertiary, size=11)
        self.log_view.setStyleSheet(
            f"QPlainTextEdit {{ background: {pal.code_bg}; color: {pal.text_secondary}; "
            f"border: 1px solid {pal.code_border}; border-radius: {RADIUS_MD}px; padding: 10px 12px; "
            f"font-family: '{FONT_MONO}', Consolas, monospace; font-size: 12px; selection-background-color: {pal.selection}; }}"
            + scrollbar_qss()
        )
        self.logs_stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")
        refresh_children(self)
        self.history_scroll.apply_theme()
        self.stats_scroll.apply_theme()
        self.reload()

    # ------------------------------------------------------------------- data
    def reload(self) -> None:
        cutoff = (datetime.now() - timedelta(days=6)).strftime("%Y-%m-%d")
        with connect() as conn:
            records = [dict(row) for row in conn.execute(
                "SELECT s.id, s.problem_set_problem_id, s.status, s.score, s.compiler, s.time_sec, "
                "s.memory_bytes, s.submitted_at, s.detail_json, s.is_preview, "
                "p.title AS ptitle, p.label AS plabel "
                "FROM submissions s LEFT JOIN problems p ON p.id = s.problem_set_problem_id "
                "WHERE s.is_preview = 0 ORDER BY s.submitted_at DESC, s.rowid DESC LIMIT 80"
            ).fetchall()]
            totals = conn.execute(
                "SELECT COUNT(*) AS total, "
                "SUM(CASE WHEN status='ACCEPTED' THEN 1 ELSE 0 END) AS accepted, "
                "SUM(CASE WHEN status NOT IN ('','JUDGING','WAITING','PENDING','QUEUED','SUBMITTED','SAVED') "
                "THEN 1 ELSE 0 END) AS judged, "
                "AVG(CASE WHEN status NOT IN ('','JUDGING','WAITING','PENDING','QUEUED','SUBMITTED','SAVED') "
                "THEN score END) AS avg_score "
                "FROM submissions WHERE is_preview = 0"
            ).fetchone()
            day_rows = conn.execute(
                "SELECT substr(submitted_at, 1, 10) AS day, COUNT(*) AS n FROM submissions "
                "WHERE is_preview = 0 AND substr(submitted_at, 1, 10) >= ? GROUP BY day",
                (cutoff,),
            ).fetchall()

        self._records = records
        self._render_history(records)
        self._render_stats(totals, day_rows)

    def _render_history(self, records: list[dict]) -> None:
        pal = palette()
        clear_layout(self.history_body)
        if not records:
            empty = EmptyState(
                "还没有判题记录",
                "在题库中解题并提交，或同步 PTA 官方记录后，这里会展示每一次判题结果。",
                "同步官方记录",
                self.history_scroll.content,
                icon="history",
                tone="accent",
                action=self._on_sync,
            )
            empty.setMinimumHeight(260)
            self.history_body.addWidget(empty)
            empty.show()
        for record in records:
            row = _HistoryRow(record)
            row.clicked.connect(self._show_detail)
            self.history_body.addWidget(row)
            row.show()
        self.history_body.addStretch(1)
        self.history_foot.setText(
            f"共显示最近 {len(records)} 条 · 点击任意行查看用例详情" if records else ""
        )
        style_label(self.history_foot, color=pal.text_tertiary, size=11)

    def _render_stats(self, totals, day_rows) -> None:
        pal = palette()
        total = int(totals["total"] or 0) if totals is not None else 0
        accepted = int(totals["accepted"] or 0) if totals is not None else 0
        judged = int(totals["judged"] or 0) if totals is not None else 0
        avg_score = totals["avg_score"] if totals is not None else None

        self.tile_submissions.set_value(str(total), "全部题目集累计")
        self.tile_accepted.set_value(str(accepted), "判定为 ACCEPTED 的提交数")
        self.tile_rate.set_value(f"{(accepted / judged * 100):.1f}%" if judged else "—", "按已判提交计算")
        self.tile_avg.set_value(f"{float(avg_score):.1f}" if avg_score is not None else "—", "按已判提交计算")

        # ---- problem-set completion
        clear_layout(self.sets_box)
        progress_items = load_all_progress()
        self.sets_count_pill.set_tone("unanswered", f"{len(progress_items)} 个")
        for item in progress_items:
            row = QWidget(self.sets_card)
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 6, 0, 6)
            layout.setSpacing(12)
            name = ElideLabel(item.title or item.problem_set_id, row)
            name.setFixedWidth(140)
            style_label(name, color=pal.text, size=12, weight=600)
            bar = ProgressBar(height=6)
            bar.set_value(item.percent)
            bar.set_color(pal.success if item.is_complete else None)
            count = QLabel(f"{item.accepted} / {item.total}", row)
            count.setFixedWidth(58)
            count.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            style_label(count, color=pal.text_secondary, size=12)
            pct = QLabel(f"{int(item.percent * 100)}%", row)
            pct.setFixedWidth(42)
            pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            style_label(pct, color=pal.text, size=12, weight=600)
            layout.addWidget(name)
            layout.addWidget(bar, 1)
            layout.addWidget(count)
            layout.addWidget(pct)
            self.sets_box.addWidget(row)
            row.show()
        if not progress_items:
            empty = EmptyState(
                "暂无题目集数据",
                "同步题库后，这里会显示每个题目集的完成度。",
                parent=self.sets_card,
                icon="layers",
                compact=True,
            )
            self.sets_box.addWidget(empty)
            empty.show()

        # ---- last 7 days
        counts = {str(row["day"]): int(row["n"]) for row in day_rows}
        days = [(datetime.now() - timedelta(days=offset)).date() for offset in range(6, -1, -1)]
        data = [(d.strftime("%m-%d"), counts.get(d.isoformat(), 0)) for d in days]
        self.chart.set_data(data)
        self.days_range.setText(f"{days[0].strftime('%Y-%m-%d')} ~ {days[-1].strftime('%m-%d')}")
        style_label(self.days_range, color=pal.text_tertiary, size=11)

    # ------------------------------------------------------------------- logs
    def _load_logs(self) -> None:
        path = data_dir() / "app.log"
        try:
            text = path.read_text(encoding="utf-8", errors="ignore") if path.exists() else ""
        except OSError:
            text = ""
        self._log_lines = text.splitlines()[-400:]
        self._render_logs()

    # ------------------------------------------------------------------ detail
    def _show_detail(self, record: dict) -> None:
        dialog = _DetailDialog(record, self)
        dialog.exec()

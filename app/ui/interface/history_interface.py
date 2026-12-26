"""记录页：判题历史、统计看板与运行日志。"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from qfluentwidgets import InfoBar

from app.core.events import bus
from app.core.pta.progress import load_set_progress
from app.infra.config import data_dir
from app.infra.db import connect
from app.ui.theme.theme_manager import _SCROLLBAR_QSS as _SCROLL_QSS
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
    apply_page_surface,
)


class _BarChart(QWidget):
    """Horizontal bar chart painted with QPainter using design tokens."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.rows: list[tuple[str, float, str]] = []
        self.setMinimumHeight(120)

    def set_data(self, rows: list[tuple[str, float, str]]) -> None:
        self.rows = rows
        self.setMinimumHeight(max(110, 24 + len(rows) * 34))
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        pal = palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        accent = QColor(pal.accent)
        track = QColor(pal.surface_alt)
        text_color = QColor(pal.text_secondary)
        muted = QColor(pal.text_tertiary)

        y = 8
        label_w = 132
        value_w = 54
        bar_x = label_w + 10
        bar_w = max(40, self.width() - bar_x - value_w - 6)
        for label, value, value_text in self.rows:
            painter.setPen(muted)
            painter.setFont(QFont(FONT_UI, 9))
            painter.drawText(0, y + 16, label[:18])

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(track)
            painter.drawRoundedRect(bar_x, y + 6, bar_w, 10, 5, 5)
            fill = int(bar_w * max(0.0, min(1.0, value)))
            if fill > 0:
                painter.setBrush(accent)
                painter.drawRoundedRect(bar_x, y + 6, fill, 10, 5, 5)

            painter.setPen(text_color)
            painter.setFont(QFont(FONT_MONO, 9))
            painter.drawText(bar_x + bar_w + 8, y + 16, value_text)
            y += 34


class _JudgeDetailDialog(QDialog):
    def __init__(self, record: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        pal = palette()
        self.setWindowTitle(f"判题详情 · {record.get('id')}")
        self.resize(640, 460)
        self.setStyleSheet(f"QDialog {{ background: {pal.bg}; }}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(SPACE_SM)

        status = str(record.get("status") or "-")
        score = record.get("score")
        head = QLabel(
            f"{status}" + (f" · 得分 {score}" if score is not None else "")
            + f" · {record.get('created_at', '')}",
            self,
        )
        head.setFont(QFont(FONT_UI, 11, QFont.Weight.DemiBold))
        head.setStyleSheet(f"color: {pal.text};")
        layout.addWidget(head)

        detail = record.get("detail_json") or "{}"
        try:
            parsed = json.loads(detail)
        except ValueError:
            parsed = {"raw": detail}
        cases = parsed.get("cases") or []
        failing = parsed.get("failing") or []

        if cases:
            table = QTableWidget(len(cases), 4, self)
            table.setHorizontalHeaderLabels(["用例", "结果", "得分", "耗时 ms"])
            table.verticalHeader().setVisible(False)
            table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            for row, case in enumerate(cases):
                for col, key in enumerate(("case", "result", "score", "time_ms")):
                    table.setItem(row, col, QTableWidgetItem(str(case.get(key, ""))))
            table.resizeColumnsToContents()
            layout.addWidget(table, 1)
        if failing:
            box = QPlainTextEdit(self)
            box.setReadOnly(True)
            box.setPlainText(json.dumps(failing, ensure_ascii=False, indent=2))
            box.setStyleSheet(
                f"QPlainTextEdit {{ background: {pal.code_bg}; color: {pal.text}; "
                f"border: 1px solid {pal.border}; border-radius: {RADIUS_MD}px; }}"
            )
            layout.addWidget(box, 1)
        if not cases and not failing:
            box = QPlainTextEdit(self)
            box.setReadOnly(True)
            box.setPlainText(json.dumps(parsed, ensure_ascii=False, indent=2))
            box.setStyleSheet(
                f"QPlainTextEdit {{ background: {pal.code_bg}; color: {pal.text}; "
                f"border: 1px solid {pal.border}; border-radius: {RADIUS_MD}px; }}"
            )
            layout.addWidget(box, 1)

        close = FlatButton("关闭", "secondary", parent=self)
        close.clicked.connect(self.accept)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)


class HistoryInterface(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("historyInterface")
        self._records: list[dict] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_LG + 8, SPACE_LG, SPACE_LG + 8, SPACE_LG)
        layout.setSpacing(SPACE_MD)

        self.header = PageHeader("记录", "判题历史、统计与运行日志")
        self.export_button = FlatButton("导出 JSON", "secondary", parent=self)
        self.export_button.clicked.connect(self._export_json)
        self.refresh_button = FlatButton("同步官方记录", "secondary", parent=self)
        self.refresh_button.clicked.connect(self._sync_official)
        self.header.add_action(self.export_button)
        self.header.add_action(self.refresh_button)
        layout.addWidget(self.header)

        # Tabs
        self.tab_bar = QWidget(self)
        tab_layout = QHBoxLayout(self.tab_bar)
        tab_layout.setContentsMargins(0, 0, 0, 0)
        tab_layout.setSpacing(SPACE_XS)
        self.tab_buttons: dict[str, FlatButton] = {}
        for key, label in (("history", "提交历史"), ("stats", "统计看板"), ("logs", "运行日志")):
            button = FlatButton(label, "ghost", parent=self.tab_bar)
            button.setFixedHeight(30)
            button.clicked.connect(lambda _c=False, k=key: self.show_page(k))
            self.tab_buttons[key] = button
            tab_layout.addWidget(button)
        tab_layout.addStretch(1)
        layout.addWidget(self.tab_bar)

        self.stack = QStackedWidget(self)
        self.history_page = self._build_history()
        self.stats_page = self._build_stats()
        self.logs_page = self._build_logs()
        for page in (self.history_page, self.stats_page, self.logs_page):
            self.stack.addWidget(page)
        layout.addWidget(self.stack, 1)

        theme_signals.changed.connect(self._apply_theme)
        bus.progress_changed.connect(self.reload)
        self._apply_theme()
        self.show_page("history")
        self.reload()

    # ------------------------------------------------------------------ pages
    def _build_history(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_SM)

        self.history_empty = EmptyState(
            "还没有提交记录", "在题库里解题并提交后，判题结果会出现在这里", "", page
        )
        self.table = QTableWidget(page)
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels(["时间", "题目", "题型", "状态", "得分", "详情"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.cellDoubleClicked.connect(self._show_detail)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.history_empty, 1)
        return page

    def _build_stats(self) -> QWidget:
        page = QWidget(self)
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = PageScroll(page)
        outer.addWidget(scroll)

        content = scroll._content
        layout = scroll.content_layout
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(SPACE_MD)

        tiles = QHBoxLayout()
        tiles.setSpacing(SPACE_SM)
        self.tile_submissions = MetricTile("总提交次数", "0", "", content)
        self.tile_accepted = MetricTile("AC 次数", "0", "", content)
        self.tile_rate = MetricTile("判题通过率", "—", "", content)
        self.tile_avg = MetricTile("平均得分", "—", "", content)
        for tile in (self.tile_submissions, self.tile_accepted, self.tile_rate, self.tile_avg):
            tiles.addWidget(tile, 1)
        layout.addLayout(tiles)

        sets_card = Card(content, padding=SPACE_LG)
        sets_layout = sets_card.layout_
        sets_layout.setSpacing(SPACE_SM)
        sets_title = QLabel("各题目集完成进度", sets_card)
        sets_title.setFont(QFont(FONT_UI, 10, QFont.Weight.DemiBold))
        sets_layout.addWidget(sets_title)
        self.sets_chart = _BarChart(sets_card)
        sets_layout.addWidget(self.sets_chart)
        layout.addWidget(sets_card)

        days_card = Card(content, padding=SPACE_LG)
        days_layout = days_card.layout_
        days_layout.setSpacing(SPACE_SM)
        days_title = QLabel("最近 7 日提交趋势", days_card)
        days_title.setFont(QFont(FONT_UI, 10, QFont.Weight.DemiBold))
        days_layout.addWidget(days_title)
        self.days_chart = _BarChart(days_card)
        days_layout.addWidget(self.days_chart)
        layout.addWidget(days_card)
        layout.addStretch(1)
        self._stats_scroll = scroll
        self._stats_content = content
        return page

    def _build_logs(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        self.log_view = QPlainTextEdit(page)
        self.log_view.setReadOnly(True)
        layout.addWidget(self.log_view, 1)
        return page

    # ------------------------------------------------------------------- tabs
    def show_page(self, key: str) -> None:
        mapping = {"history": self.history_page, "stats": self.stats_page, "logs": self.logs_page}
        self.stack.setCurrentWidget(mapping[key])
        for name, button in self.tab_buttons.items():
            button.set_variant("secondary" if name == key else "ghost")

    # ------------------------------------------------------------------ theme
    def _apply_theme(self) -> None:
        pal = palette()
        from app.ui.theme.theme_manager import style_scrollbars

        self.header.apply_theme()
        for button in self.tab_buttons.values():
            button.apply_theme()
        self.history_empty.apply_theme()
        for tile in (self.tile_submissions, self.tile_accepted, self.tile_rate, self.tile_avg):
            tile.apply_theme()
        for card in self.stats_page.findChildren(Card):
            card.apply_theme()
        for label in self.stats_page.findChildren(QLabel):
            if label.font().weight() == QFont.Weight.DemiBold:
                label.setStyleSheet(f"color: {pal.text}; background: transparent;")
        self._stats_content.setStyleSheet("background: transparent;")
        style_scrollbars(self._stats_scroll)
        self._stats_scroll.apply_theme()
        self._stats_scroll.setStyleSheet(self._stats_scroll.styleSheet() + _SCROLL_QSS)
        apply_page_surface(self)
        self.table.setStyleSheet(
            f"QTableWidget {{ background: transparent; border: none; color: {pal.text}; "
            f"gridline-color: {pal.border}; }}"
            f"QHeaderView::section {{ background: transparent; color: {pal.text_tertiary}; "
            f"border: none; border-bottom: 1px solid {pal.border}; padding: 6px 4px; }}"
            f"QTableWidget::item {{ padding: 6px 4px; border-bottom: 1px solid {pal.border}; }}"
            f"QTableWidget::item:selected {{ background: {pal.selection}; color: {pal.text}; }}"
        )
        self.log_view.setStyleSheet(
            f"QPlainTextEdit {{ background: {pal.code_bg}; color: {pal.text_secondary}; "
            f"border: 1px solid {pal.border}; border-radius: {RADIUS_MD}px; "
            f"font-family: {FONT_MONO}; font-size: 12px; padding: 8px; }}"
        )
        self.sets_chart.update()
        self.days_chart.update()

    # ------------------------------------------------------------------- data
    def reload(self) -> None:
        with connect() as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM submissions ORDER BY created_at DESC, rowid DESC LIMIT 300"
            ).fetchall()]
            totals = conn.execute(
                "SELECT COUNT(*) AS total, "
                "SUM(CASE WHEN status NOT IN ('SUBMITTED','SAVED','') THEN 1 ELSE 0 END) AS judged, "
                "SUM(CASE WHEN status='ACCEPTED' THEN 1 ELSE 0 END) AS accepted, "
                "AVG(CASE WHEN status NOT IN ('SUBMITTED','SAVED','') THEN score END) AS avg_score "
                "FROM submissions"
            ).fetchone()
            by_day = conn.execute(
                "SELECT substr(created_at,1,10) AS day, COUNT(*) AS n FROM submissions "
                "GROUP BY day ORDER BY day DESC LIMIT 30"
            ).fetchall()
            titles = {r["id"]: r["title"] for r in conn.execute(
                "SELECT id, title FROM problems"
            ).fetchall()}
        self._records = rows
        self._titles = titles
        self._totals = dict(totals) if totals else {}
        self._by_day = {str(r["day"]): int(r["n"]) for r in by_day}
        self._render_table(rows)
        self._render_stats()
        self._render_logs()

    def _render_table(self, rows: list[dict]) -> None:
        pal = palette()
        self.history_empty.setVisible(not rows)
        self.table.setVisible(bool(rows))
        self.table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            pid = str(row.get("problem_set_problem_id") or "")
            values = [
                str(row.get("created_at") or "")[:19],
                self._titles.get(pid, pid) or "—",
                self._type_label(str(row.get("problem_type") or "")),
                self._status_label(str(row.get("status") or "")),
                "" if row.get("score") is None else f"{float(row['score']):g}",
                "双击查看",
            ]
            status = str(row.get("status") or "")
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == 3:
                    if status == "ACCEPTED":
                        item.setForeground(QColor(pal.success))
                    elif status in ("SUBMITTED", "SAVED", ""):
                        item.setForeground(QColor(pal.accent))
                    else:
                        item.setForeground(QColor(pal.danger))
                elif col == 0 or col == 4:
                    item.setForeground(QColor(pal.text_tertiary))
                if col == 5:
                    item.setForeground(QColor(pal.text_tertiary))
                self.table.setItem(index, col, item)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setStretchLastSection(True)

    @staticmethod
    def _type_label(value: str) -> str:
        return {
            "PROGRAMMING": "编程", "MULTIPLE_CHOICE": "单选",
            "MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER": "多选",
            "TRUE_OR_FALSE": "判断", "FILL_IN_THE_BLANK": "填空",
        }.get(value, value)

    @staticmethod
    def _status_label(value: str) -> str:
        return {
            "ACCEPTED": "通过", "WRONG_ANSWER": "答案错误", "RUNTIME_ERROR": "运行错误",
            "COMPILE_ERROR": "编译错误", "TIME_LIMIT_EXCEEDED": "超时",
            "MEMORY_LIMIT_EXCEEDED": "内存超限", "PARTIAL_SOLVED": "部分得分",
            "PRESENTATION_ERROR": "格式错误", "OUTPUT_LIMIT_EXCEEDED": "输出超限",
            "NON_ZERO_EXIT_CODE": "非零退出",
            "SUBMITTED": "已提交", "SAVED": "已保存",
        }.get(value, value or "—")

    def _render_stats(self) -> None:
        totals = getattr(self, "_totals", {}) or {}
        total = int(totals.get("total") or 0)
        judged = int(totals.get("judged") or 0)
        accepted = int(totals.get("accepted") or 0)
        avg = totals.get("avg_score")
        self.tile_submissions.set_value(str(total))
        self.tile_accepted.set_value(str(accepted))
        self.tile_rate.set_value(f"{(accepted / judged * 100):.1f}%" if judged else "—")
        self.tile_avg.set_value(f"{float(avg):.1f}" if avg is not None else "—")

        # Same aggregation the workbench and problem-list header read from.
        progress_items = load_set_progress()
        self.sets_chart.set_data([
            (item.title, item.percent, f"{item.accepted}/{item.total}")
            for item in progress_items
        ] or [("暂无数据", 0.0, "0/0")])

        dates = [datetime.now().date() - timedelta(days=i) for i in range(6, -1, -1)]
        by_day = getattr(self, "_by_day", {}) or {}
        max_count = max([by_day.get(d.isoformat(), 0) for d in dates] + [1])
        self.days_chart.set_data([
            (d.strftime("%m-%d"), by_day.get(d.isoformat(), 0) / max_count,
             str(by_day.get(d.isoformat(), 0)))
            for d in dates
        ])

    def _render_logs(self) -> None:
        log_path = data_dir() / "app.log"
        if log_path.is_file():
            text = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-500:]
            self.log_view.setPlainText("\n".join(text))
            self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())

    # ---------------------------------------------------------------- actions
    def _sync_official(self) -> None:
        window = self.window()
        exams = getattr(window, "exams_interface", None)
        if exams is not None:
            exams.sync_history()

    def _show_detail(self, row: int, _col: int) -> None:
        if not (0 <= row < len(self._records)):
            return
        record = self._records[row]
        _JudgeDetailDialog(record, self).exec()

    def _export_json(self) -> None:
        from PyQt6.QtWidgets import QFileDialog

        path_str, _ = QFileDialog.getSaveFileName(
            self, "导出提交记录", "pta_records.json", "JSON Files (*.json)"
        )
        if not path_str:
            return
        with connect() as conn:
            data = {
                "answers": [dict(r) for r in conn.execute("SELECT * FROM answers").fetchall()],
                "submissions": [dict(r) for r in conn.execute("SELECT * FROM submissions").fetchall()],
                "custom_tests": [dict(r) for r in conn.execute("SELECT * FROM custom_tests").fetchall()],
            }
        try:
            Path(path_str).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            InfoBar.success("导出成功", path_str, parent=self)
        except OSError as exc:
            InfoBar.warning("导出失败", str(exc), parent=self)

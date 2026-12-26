"""Submission history, local statistics and JSON export."""

from __future__ import annotations

import json
from pathlib import Path

from PyQt6.QtWidgets import QFileDialog, QHBoxLayout, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from qfluentwidgets import BodyLabel, InfoBar, PrimaryPushButton, PushButton, SubtitleLabel, TitleLabel

from app.infra.db import connect
from app.infra.logger import logger


class HistoryInterface(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("historyInterface")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 28, 36, 28)
        layout.setSpacing(14)

        header = QHBoxLayout()
        header.addWidget(TitleLabel("提交记录"))
        header.addStretch(1)
        self.export_button = PushButton("导出 JSON", self)
        self.export_button.clicked.connect(self._export_json)
        self.refresh_button = PrimaryPushButton("刷新", self)
        self.refresh_button.clicked.connect(self.reload)
        header.addWidget(self.export_button)
        header.addWidget(self.refresh_button)
        layout.addLayout(header)

        self.stats_label = SubtitleLabel("统计加载中…", self)
        layout.addWidget(self.stats_label)
        layout.addWidget(BodyLabel("客观题交卷前不返回对错；编程题可在此查看提交状态与判题详情。"))

        self.table = QTableWidget(self)
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["时间", "题目 ID", "题型", "状态", "得分"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, 1)

        self.reload()

    def reload(self) -> None:
        with connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM problems").fetchone()[0]
            answers = conn.execute("SELECT COUNT(*) FROM answers").fetchone()[0]
            rows = conn.execute(
                "SELECT created_at, problem_set_problem_id, problem_type, status, score "
                "FROM submissions ORDER BY created_at DESC LIMIT 200"
            ).fetchall()

        self.stats_label.setText(
            f"缓存题目 {total} · 已生成答案 {answers} · 提交记录 {len(rows)}"
        )
        self.table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            values = [
                str(row["created_at"] or ""),
                str(row["problem_set_problem_id"] or ""),
                str(row["problem_type"] or ""),
                str(row["status"] or ""),
                "" if row["score"] is None else str(row["score"]),
            ]
            for col, value in enumerate(values):
                self.table.setItem(index, col, QTableWidgetItem(value))
        self.table.resizeColumnsToContents()

    def _export_json(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self, "导出提交记录", "pta_records.json", "JSON Files (*.json)"
        )
        if not path_str:
            return
        with connect() as conn:
            data = {
                "answers": [dict(r) for r in conn.execute("SELECT * FROM answers").fetchall()],
                "submissions": [dict(r) for r in conn.execute("SELECT * FROM submissions").fetchall()],
            }
        try:
            Path(path_str).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            logger.info("已导出记录到 %s", path_str)
            InfoBar.success("导出成功", path_str, parent=self)
        except OSError as exc:
            InfoBar.warning("导出失败", str(exc), parent=self)

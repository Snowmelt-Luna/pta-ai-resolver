"""Overview / dashboard with live local statistics."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from qfluentwidgets import BodyLabel, CardWidget, PushButton, SubtitleLabel, TitleLabel

from app.core.events import bus
from app.infra.db import connect


class OverviewInterface(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("overviewInterface")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 28, 36, 28)
        layout.setSpacing(18)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        header = QHBoxLayout()
        header.addWidget(TitleLabel("PTA AI Resolver"))
        header.addStretch(1)
        refresh = PushButton("刷新统计", self)
        refresh.clicked.connect(self.reload)
        header.addWidget(refresh)
        layout.addLayout(header)

        layout.addWidget(BodyLabel("面向普通用户的 Windows 桌面端 PTA 辅助工具 · 本地运行，凭据 DPAPI 加密"))

        card = CardWidget(self)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 20, 24, 20)
        card_layout.setSpacing(10)
        card_layout.addWidget(SubtitleLabel("本地概览"))
        self.stats_label = BodyLabel("加载中…", self)
        card_layout.addWidget(self.stats_label)
        card_layout.addWidget(BodyLabel("· 登录：内置浏览器打开官方页面，完成后自动采集 Cookie"))
        card_layout.addWidget(BodyLabel("· 解题：云端 AI + AST 审查 + Windows 沙箱样例验证"))
        card_layout.addWidget(BodyLabel("· 提交：客观题按题型整卷提交，编程题逐题提交并跟踪判题"))
        layout.addWidget(card)
        layout.addStretch(1)

        bus.session_changed.connect(lambda _ok: self.reload())
        self.reload()

    def reload(self) -> None:
        with connect() as conn:
            sets = conn.execute("SELECT COUNT(*) FROM problem_sets").fetchone()[0]
            problems = conn.execute("SELECT COUNT(*) FROM problems").fetchone()[0]
            answers = conn.execute("SELECT COUNT(*) FROM answers").fetchone()[0]
            submissions = conn.execute("SELECT COUNT(*) FROM submissions").fetchone()[0]
        self.stats_label.setText(
            f"题目集 {sets} · 缓存题目 {problems} · 已生成答案 {answers} · 提交记录 {submissions}"
        )

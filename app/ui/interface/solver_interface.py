"""Solver workbench UI: browse, solve, edit, submit, poll judge and repair."""

from __future__ import annotations

import html
import json
import re

from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QSplitter, QVBoxLayout, QWidget

from qfluentwidgets import (
    BodyLabel,
    ComboBox,
    InfoBar,
    ListWidget,
    MessageBox,
    PlainTextEdit,
    PrimaryPushButton,
    PushButton,
    SubtitleLabel,
    TextBrowser,
    TitleLabel,
)

from app.core.coordinator import TaskCoordinator
from app.core.events import bus
from app.core.feedback_loop import FeedbackLoop, RepairOutcome
from app.core.pta.client import PtaClient
from app.core.pta.models import Problem
from app.core.pta.submitter import SubmitOutcome, Submitter
from app.core.solver.loop import SolveResult
from app.infra.config import Settings
from app.infra.db import connect


class _SubmitSignals(QObject):
    done = pyqtSignal(object, object)  # (payload, error_message)


class _SubmitWorker(QObject):
    def __init__(
        self,
        submitter: Submitter,
        feedback_loop: FeedbackLoop,
        mode: str,
        exam_id: str,
        problems: list[Problem] | None = None,
        results: list[SolveResult] | None = None,
        problem: Problem | None = None,
        code: str = "",
    ) -> None:
        super().__init__()
        self.submitter = submitter
        self.feedback_loop = feedback_loop
        self.mode = mode
        self.exam_id = exam_id
        self.problems = problems or []
        self.results = results or []
        self.problem = problem
        self.code = code
        self.signals = _SubmitSignals()

    def run(self) -> None:
        try:
            if self.mode == "submit":
                outcomes = self.submitter.submit_solved(self.exam_id, self.problems, self.results)
                judges = []
                for outcome in outcomes:
                    for sid in outcome.submission_ids:
                        judges.append(self.submitter.poll_judge(self.exam_id, sid))
                payload = {"outcomes": outcomes, "judges": judges}
            elif self.mode == "end":
                self.submitter.end_exam(self.exam_id, force_confirm=True)
                payload = {}
            elif self.mode == "repair" and self.problem is not None:
                payload = self.feedback_loop.repair_and_resubmit(
                    self.exam_id, self.problem, self.code
                )
            elif self.mode == "submit_edited" and self.problem is not None:
                payload = self.feedback_loop.verify_and_submit_code(
                    self.exam_id, self.problem, self.code
                )
            else:
                raise ValueError(f"未知操作: {self.mode}")
            self.signals.done.emit(payload, None)
        except Exception as exc:  # noqa: BLE001
            self.signals.done.emit(None, str(exc))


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
        self._results: dict[str, SolveResult] = {}
        self._submission_status: dict[str, str] = {}
        self.exam_id = ""
        self._action_thread: QThread | None = None
        self._action_worker: _SubmitWorker | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.addWidget(TitleLabel("解题台"))
        header.addStretch(1)
        self.set_combo = ComboBox(self)
        self.set_combo.setFixedWidth(190)
        self.set_combo.setFixedHeight(34)
        self.set_combo.currentIndexChanged.connect(self._load_problems)
        self.reload_button = PushButton("加载缓存", self)
        self.reload_button.clicked.connect(self.reload_sets)
        self.solve_button = PrimaryPushButton("解题当前题", self)
        self.solve_button.clicked.connect(self._solve_current)
        self.batch_button = PrimaryPushButton("批量解题", self)
        self.batch_button.clicked.connect(self._solve_batch)
        self.submit_button = PrimaryPushButton("提交已解题", self)
        self.submit_button.clicked.connect(self._submit_solved)
        self.submit_edited_button = PushButton("提交当前代码", self)
        self.submit_edited_button.clicked.connect(self._submit_edited)
        self.repair_button = PushButton("判题回灌修复", self)
        self.repair_button.clicked.connect(self._repair_current)
        self.end_button = PushButton("交卷", self)
        self.end_button.clicked.connect(self._end_exam)
        self.stop_button = PushButton("停止", self)
        self.stop_button.clicked.connect(self.coordinator.stop)
        for widget in (
            self.set_combo, self.reload_button, self.solve_button, self.batch_button,
            self.submit_button, self.submit_edited_button, self.repair_button,
            self.end_button, self.stop_button,
        ):
            header.addWidget(widget)
        layout.addLayout(header)

        layout.addWidget(BodyLabel(
            "AI 生成 → AST 审查 → 本地样例验证 → 提交 → 判题回查；右侧可手工编辑代码后提交，或用失败用例回灌修复。"
        ))

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.problem_list = ListWidget(self)
        self.problem_list.setFixedWidth(250)
        self.problem_list.itemClicked.connect(self._on_problem_selected)
        self.statement_view = TextBrowser(self)
        self.answer_view = PlainTextEdit(self)
        self.answer_view.setPlaceholderText("AI 生成的代码/答案显示在此，可直接编辑后提交。")
        splitter.addWidget(self.problem_list)
        splitter.addWidget(self.statement_view)
        splitter.addWidget(self.answer_view)
        splitter.setStretchFactor(1, 3)
        splitter.setStretchFactor(2, 2)
        layout.addWidget(splitter, 1)

        self.status_label = SubtitleLabel("等待加载题目…", self)
        layout.addWidget(self.status_label)

        self.coordinator.task_started.connect(self._on_task_started)
        self.coordinator.task_done.connect(self._on_task_done)
        self.coordinator.batch_done.connect(self._on_batch_done)
        bus.problem_sets_loaded.connect(lambda _sets: self.reload_sets())
        bus.session_changed.connect(lambda _ok: self.reload_sets())
        self.reload_sets()

    def reload_sets(self) -> None:
        with connect() as conn:
            rows = conn.execute("SELECT id, title FROM problem_sets ORDER BY cached_at DESC").fetchall()
        current = self.set_combo.currentText()
        self.set_combo.blockSignals(True)
        self.set_combo.clear()
        for row in rows:
            self.set_combo.addItem(row["title"] or row["id"], userData=row["id"])
        self.set_combo.blockSignals(False)
        if current:
            index = self.set_combo.findText(current)
            if index >= 0:
                self.set_combo.setCurrentIndex(index)
        self._load_problems()

    def _current_set_id(self) -> str:
        return str(self.set_combo.currentData() or "")

    def _refresh_submission_status(self) -> None:
        with connect() as conn:
            rows = conn.execute(
                "SELECT problem_set_problem_id, status FROM submissions "
                "ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        self._submission_status = {}
        for row in rows:
            pid = row["problem_set_problem_id"]
            if pid and pid not in self._submission_status:
                self._submission_status[pid] = str(row["status"] or "")

    def _load_problems(self) -> None:
        psid = self._current_set_id()
        with connect() as conn:
            row = conn.execute("SELECT exam_id FROM problem_sets WHERE id=?", (psid,)).fetchone()
        self.exam_id = str(row["exam_id"] or "") if row else ""
        self._problems = PtaClient.load_cached_problems(psid) if psid else []
        self._refresh_submission_status()
        self.problem_list.clear()
        for index, problem in enumerate(self._problems, 1):
            from PyQt6.QtWidgets import QListWidgetItem

            status = self._submission_status.get(problem.id, "")
            mark = " ✓" if status == "ACCEPTED" else (" ✗" if status else "")
            item = QListWidgetItem(f"[{index}] {problem.title[:32]}{mark}")
            item.setData(Qt.ItemDataRole.UserRole, problem.id)
            self.problem_list.addItem(item)
        if self._problems:
            self.problem_list.setCurrentRow(0)
            self._on_problem_selected(self.problem_list.item(0))
        else:
            self.statement_view.setPlainText("暂无缓存题目，请先在「试卷与题库」刷新并选择一个题目集。")
            self.answer_view.clear()

    def _on_problem_selected(self, item) -> None:
        pid = item.data(Qt.ItemDataRole.UserRole)
        problem = next((p for p in self._problems if p.id == pid), None)
        if problem is None:
            return
        status = self._submission_status.get(problem.id, "")
        self.statement_view.setHtml(self._statement_html(problem, status))
        result = self._results.get(pid)
        self.answer_view.setPlainText(self._format_result(result) if result else "")
        self.statement_view.verticalScrollBar().setValue(0)
        self.answer_view.verticalScrollBar().setValue(0)

    @staticmethod
    def _statement_html(problem: Problem, status: str) -> str:
        raw = (
            f"[{problem.problem_type.value}] {problem.title}\n"
            f"最近判题：{status or '未提交'}\n\n{problem.content}"
        )
        safe = html.escape(raw)
        safe = re.sub(
            r"~/([\w.\-/]+\.(?:jpg|jpeg|png|gif|webp|bmp))",
            r'<img src="https://images.ptausercontent.com/\1" style="max-width:100%;border-radius:6px;">',
            safe,
        )
        return safe.replace("\n", "<br/>")

    @staticmethod
    def _format_result(result: SolveResult) -> str:
        if result.code:
            return f"# {result.status} · 尝试 {result.attempts} 轮 · {result.detail}\n{result.code}"
        if result.payload:
            return (
                f"# {result.status} · {result.detail}\n"
                + json.dumps(result.payload, ensure_ascii=False, indent=2)
            )
        return f"# {result.status} · {result.detail}"

    def _selected_problem(self) -> Problem | None:
        item = self.problem_list.currentItem()
        if item is None:
            return None
        pid = item.data(Qt.ItemDataRole.UserRole)
        return next((p for p in self._problems if p.id == pid), None)

    def _solve_current(self) -> None:
        problem = self._selected_problem()
        if problem is None:
            InfoBar.warning("未选题目", "请先选择一道题目", parent=self)
            return
        self.coordinator.solve_one(problem)

    def _solve_batch(self) -> None:
        if not self._problems:
            InfoBar.warning("无题目", "请先加载缓存题目", parent=self)
            return
        self.coordinator.solve_batch(self._problems)

    def _run_action(self, mode: str, problem: Problem | None = None) -> None:
        if not self.exam_id:
            InfoBar.warning("缺少 exam_id", "请先在「试卷与题库」刷新题目集", parent=self)
            return
        if self._action_thread is not None and self._action_thread.isRunning():
            return
        results = [r for r in self._results.values() if r.ok]
        if mode == "submit" and not results:
            InfoBar.warning("无已解题目", "请先运行解题并确认至少一题通过本地验证", parent=self)
            return
        code = self.answer_view.toPlainText().strip() if mode in ("repair", "submit_edited") else ""
        if mode in ("repair", "submit_edited") and not code:
            InfoBar.warning("无代码", "请先解题或手工输入代码", parent=self)
            return

        self._action_thread = QThread(self)
        self._action_worker = _SubmitWorker(
            self.submitter, self.feedback_loop, mode, self.exam_id,
            self._problems, results, problem, code,
        )
        self._action_worker.moveToThread(self._action_thread)
        self._action_thread.started.connect(self._action_worker.run)
        self._action_worker.signals.done.connect(self._on_action_done)
        self._action_worker.signals.done.connect(self._action_thread.quit)
        self._action_thread.finished.connect(self._cleanup_action_thread)
        self._action_thread.start()
        self.status_label.setText("正在与 PTA 通信…")

    def _cleanup_action_thread(self) -> None:
        self._action_thread = None
        self._action_worker = None

    def _submit_solved(self) -> None:
        self._run_action("submit")

    def _submit_edited(self) -> None:
        problem = self._selected_problem()
        if problem is None:
            return
        self._run_action("submit_edited", problem)

    def _repair_current(self) -> None:
        problem = self._selected_problem()
        if problem is None:
            return
        self._run_action("repair", problem)

    def _end_exam(self) -> None:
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
        if error:
            self.status_label.setText(f"操作失败：{error}")
            InfoBar.warning("操作失败", error, parent=self)
            return

        if isinstance(payload, RepairOutcome):
            text = f"判题 {payload.judge_status or payload.status} · 得分 {payload.score}"
            self.status_label.setText(text)
            InfoBar.success("提交完成", text, parent=self)
        elif isinstance(payload, dict) and "outcomes" in payload:
            outcomes: list[SubmitOutcome] = payload["outcomes"]
            judges: list[dict] = payload["judges"]
            ok = sum(1 for o in outcomes if o.ok)
            accepted = sum(1 for j in judges if j.get("status") == "ACCEPTED")
            self.status_label.setText(f"提交 {ok}/{len(outcomes)} 成功 · 判题通过 {accepted}/{len(judges)}")
            InfoBar.success("提交完成", f"判题通过 {accepted}/{len(judges)}", parent=self)
        else:
            self.status_label.setText("已交卷")

        self._refresh_submission_status()
        current = self.problem_list.currentItem()
        selected_id = current.data(Qt.ItemDataRole.UserRole) if current else ""
        self._load_problems()
        if selected_id:
            for index in range(self.problem_list.count()):
                item = self.problem_list.item(index)
                if item.data(Qt.ItemDataRole.UserRole) == selected_id:
                    self.problem_list.setCurrentItem(item)
                    break

    def _on_task_started(self, problem_id: str) -> None:
        self.status_label.setText(f"正在解题：{problem_id} …")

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
        self.status_label.setText(f"{result.problem_id}：{result.status} · {result.detail}")
        for index in range(self.problem_list.count()):
            item = self.problem_list.item(index)
            if item.data(Qt.ItemDataRole.UserRole) == result.problem_id:
                if item.isSelected():
                    self.answer_view.setPlainText(self._format_result(result))
                break

    def _on_batch_done(self, results: list[SolveResult]) -> None:
        ok = sum(1 for r in results if r.ok)
        total = len(results)
        if total == 1:
            title = "解题完成"
            detail = f"{results[0].status} · {results[0].detail}" if results else ""
        else:
            title = "批量解题完成"
            detail = f"{ok}/{total} 题生成并通过本地校验"
        self.status_label.setText(f"{title}：{ok}/{total} 成功")
        InfoBar.success(title, detail, parent=self)

"""Problem sets & exams browser (read-only fetch, parse and cache)."""

from __future__ import annotations

from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QSplitter, QVBoxLayout, QWidget

from qfluentwidgets import BodyLabel, InfoBar, ListWidget, PrimaryPushButton, TextBrowser, TitleLabel

from app.core.events import bus
from app.core.pta.client import PtaClient
from app.core.pta.session import SessionKeeper
from app.infra.config import Settings
from app.infra.logger import logger


class _FetchWorker(QObject):
    done = pyqtSignal(object, object)  # (payload, error_message)

    def __init__(self, cookies: dict[str, str], settings: Settings, mode: str,
                 problem_set_id: str = "", exam_id: str = "") -> None:
        super().__init__()
        self.cookies = dict(cookies)
        self.settings = settings
        self.mode = mode
        self.problem_set_id = problem_set_id
        self.exam_id = exam_id

    def run(self) -> None:
        session = SessionKeeper(self.settings)
        session.set_cookies(self.cookies, persist=False)
        try:
            client = PtaClient(session)
            if self.mode == "sets":
                sets = client.list_problem_sets()
                PtaClient.cache_problem_sets(sets)
                self.done.emit(sets, None)
            else:
                problems = client.fetch_exam_problems(self.problem_set_id)
                self.done.emit(problems, None)
        except Exception as exc:  # noqa: BLE001 - report any protocol/network error to UI
            logger.warning("拉取数据失败: %s", exc)
            self.done.emit([], str(exc))
        finally:
            session.client.close()


class ExamsInterface(QWidget):
    def __init__(self, settings: Settings, session: SessionKeeper, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("examsInterface")
        self.settings = settings
        self.session = session
        self._thread: QThread | None = None
        self._worker: _FetchWorker | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 28, 36, 28)
        layout.setSpacing(16)

        header = QHBoxLayout()
        header.addWidget(TitleLabel("试卷与题库"))
        header.addStretch(1)
        self.refresh_button = PrimaryPushButton("刷新题目集", self)
        self.refresh_button.setFixedWidth(140)
        self.refresh_button.clicked.connect(self.refresh_sets)
        header.addWidget(self.refresh_button)
        layout.addLayout(header)

        layout.addWidget(BodyLabel("登录后拉取题目集与题面，自动补齐选项、提取样例并写入本地缓存。"))

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.set_list = ListWidget(self)
        self.set_list.setFixedWidth(320)
        self.set_list.itemClicked.connect(self._on_set_selected)
        self.preview = TextBrowser(self)
        self.preview.setOpenExternalLinks(False)
        splitter.addWidget(self.set_list)
        splitter.addWidget(self.preview)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, 1)

        bus.session_changed.connect(self._on_session_changed)
        self._on_session_changed(False)

    def _on_session_changed(self, logged_in: bool) -> None:
        self.refresh_button.setEnabled(logged_in)
        if logged_in:
            self.refresh_sets()

    def _start_fetch(self, mode: str, problem_set_id: str = "", exam_id: str = "") -> None:
        if not self.session.cookies:
            InfoBar.warning("未登录", "请先完成 PTA 登录", parent=self)
            return
        if self._thread is not None and self._thread.isRunning():
            return

        self._thread = QThread(self)
        self._worker = _FetchWorker(
            self.session.cookies, self.settings, mode, problem_set_id, exam_id
        )
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.done.connect(self._on_fetch_done)
        self._worker.done.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup_thread)
        self._thread.start()
        bus.status_changed.emit("正在拉取 PTA 数据…")

    def _cleanup_thread(self) -> None:
        self._thread = None
        self._worker = None

    def refresh_sets(self) -> None:
        self._start_fetch("sets")

    def _on_set_selected(self, item) -> None:
        psid = item.data(Qt.ItemDataRole.UserRole)
        exam_id = item.data(Qt.ItemDataRole.UserRole + 1)
        title = item.text()
        self.preview.setPlainText(f"正在加载《{title}》的题目…")
        self._start_fetch("problems", psid, exam_id)

    def _on_fetch_done(self, payload: object, error: str | None) -> None:
        bus.status_changed.emit("拉取完成" if not error else "拉取失败")
        if error:
            InfoBar.warning("拉取失败", error, parent=self)
            return

        if self._worker is not None and self._worker.mode == "sets":
            self._render_sets(payload or [])  # type: ignore[arg-type]
        else:
            self._render_problems(payload or [])  # type: ignore[arg-type]

    def _render_sets(self, sets: list[dict]) -> None:
        self.set_list.clear()
        if not sets:
            self.preview.setPlainText("当前账号下未拉取到题目集。")
            return
        for item in sets:
            title = item.get("title") or item.get("name") or "(未命名题目集)"
            psid = str(item.get("id") or item.get("problemSetId") or "")
            exam_id = str(item.get("examId") or "")
            label = f"{title}"
            if item.get("endAt"):
                label += f"  ·  截止 {str(item['endAt'])[:16]}"
            from PyQt6.QtWidgets import QListWidgetItem

            row = QListWidgetItem(label)
            row.setData(Qt.ItemDataRole.UserRole, psid)
            row.setData(Qt.ItemDataRole.UserRole + 1, exam_id)
            self.set_list.addItem(row)
        self.preview.setPlainText(f"共 {len(sets)} 个题目集，选择左侧条目查看题面与样例。")
        bus.problem_sets_loaded.emit(sets)

    def _render_problems(self, problems: list) -> None:
        if not problems:
            self.preview.setPlainText("该题目集暂无支持的题型题目。")
            return
        parts: list[str] = []
        for index, problem in enumerate(problems, 1):
            parts.append(
                f"[{index}] {problem.problem_type.value} · {problem.title}\n"
                f"{problem.content}\n"
                + (
                    "\n".join(f"样例输入：\n{s.input}\n样例输出：\n{s.output}" for s in problem.samples)
                    if problem.samples else ""
                )
                + "\n" + "-" * 60
            )
        self.preview.setPlainText("\n\n".join(parts))

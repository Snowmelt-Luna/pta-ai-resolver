"""Problem sets & exams browser (read-only fetch, parse and cache)."""

from __future__ import annotations

from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QSplitter, QVBoxLayout, QWidget

from qfluentwidgets import BodyLabel, InfoBar, ListWidget, PrimaryPushButton, TextBrowser, TitleLabel

from app.core.events import bus
from app.core.pta.client import PtaClient
from app.core.pta.history_sync import sync_all as sync_official_history
from app.core.pta.session import SessionKeeper
from app.infra.config import Settings
from app.infra.db import connect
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
            elif self.mode == "sync":
                payload = self._sync(client)
                self.done.emit(payload, None)
            elif self.mode == "history":
                payload = self._sync_history(client)
                self.done.emit(payload, None)
            else:
                problems = client.fetch_exam_problems(self.problem_set_id)
                self.done.emit(problems, None)
        except Exception as exc:  # noqa: BLE001 - report any protocol/network error to UI
            logger.warning("拉取数据失败: %s", exc)
            self.done.emit([], str(exc))
        finally:
            session.client.close()

    def _sync(self, client: PtaClient) -> dict:
        """Refresh problem sets, fetch missing problem bodies, then merge official history."""
        sets = client.list_problem_sets()
        PtaClient.cache_problem_sets(sets)
        with connect() as conn:
            cached = {r[0] for r in conn.execute("SELECT DISTINCT problem_set_id FROM problems")}
        fetched_problems = 0
        for item in sets:
            psid = str(item.get("id") or item.get("problemSetId") or "")
            if not psid or psid in cached:
                continue
            fetched_problems += len(client.fetch_exam_problems(psid))
        synced = self._sync_history(client)
        return {"sets": len(sets), "problems": fetched_problems, "submissions": synced}

    def _sync_history(self, client: PtaClient) -> int:
        with connect() as conn:
            rows = conn.execute("SELECT id, exam_id FROM problem_sets").fetchall()
        exam_by_set = {str(r["id"]): str(r["exam_id"] or "") for r in rows}
        return sync_official_history(
            client.session.client,
            self.settings.pta.passport_api_url,
            exam_by_set,
        )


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

    def refresh_all(self) -> None:
        """Pull problem sets, missing problem bodies and official submission history."""
        self._start_fetch("sync")

    def sync_history(self) -> None:
        self._start_fetch("history")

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

        mode = self._worker.mode if self._worker is not None else ""
        if mode == "sets":
            self._render_sets(payload or [])  # type: ignore[arg-type]
        elif mode in ("sync", "history"):
            if isinstance(payload, dict) and "sets" in payload:
                logger.info(
                    "同步完成：%d 个题目集，补拉 %d 道题，官方提交记录 %d 条",
                    payload.get("sets", 0), payload.get("problems", 0),
                    payload.get("submissions", 0),
                )
            bus.progress_changed.emit()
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

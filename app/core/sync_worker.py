"""Background sync of PTA data into the local cache.

Modes:
* ``auto``  – refresh sets + statuses + submissions, fetching problem statements
              only for sets that are not cached yet.
* ``full``  – re-fetch every problem statement (manual "更新题库").
* ``sets``  – only refresh the problem-set list and metadata.
"""

from __future__ import annotations

from PyQt6.QtCore import QThread, pyqtSignal

from app.core.pta.client import PtaClient
from app.core.pta.session import SessionKeeper
from app.core.pta.sync import (
    SyncReport,
    refresh_statuses,
    sync_problem_sets,
    sync_problems,
    sync_submissions,
)
from app.infra.config import Settings
from app.infra.db import connect
from app.infra.logger import logger


class SyncWorker(QThread):
    progressed = pyqtSignal(str)
    synced = pyqtSignal(object)       # SyncReport
    failed = pyqtSignal(str)

    def __init__(self, settings: Settings, cookie_records: list[dict[str, str]],
                 mode: str = "auto", parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.cookie_records = [dict(r) for r in cookie_records]
        self.mode = mode

    @staticmethod
    def _cached_count(problem_set_id: str) -> int:
        with connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM problems WHERE problem_set_id=?", (problem_set_id,)
            ).fetchone()
        return int(row[0]) if row else 0

    def run(self) -> None:  # noqa: D401 - QThread entry
        session = SessionKeeper(self.settings)
        try:
            session.set_cookie_records(self.cookie_records, persist=False)
            client = PtaClient(session)
            report = SyncReport()

            self.progressed.emit("正在同步题目集列表…")
            sets = sync_problem_sets(client)
            report.sets = len(sets)

            user_id = ""
            if self.mode != "sets":
                try:
                    user_id = client.current_user_id()
                except Exception as exc:  # noqa: BLE001
                    report.errors.append(f"读取当前用户失败: {exc}")

            for item in sets:
                if self.mode == "sets":
                    continue
                name = (item.title or item.id)[:18]
                self.progressed.emit(f"同步题目集：{name}")
                need_problems = self.mode == "full" or self._cached_count(item.id) == 0
                try:
                    if need_problems:
                        problems = sync_problems(client, item.id)
                        report.problems += len(problems)
                        report.statuses += sum(1 for p in problems if p.problem_status)
                    else:
                        report.statuses += refresh_statuses(client, item.id)
                except Exception as exc:  # noqa: BLE001 - one bad set must not abort
                    logger.warning("同步题目集 %s 失败: %s", item.id, exc)
                    report.errors.append(f"{item.title}: {exc}")
                if user_id:
                    try:
                        report.submissions += sync_submissions(client, item.id, user_id)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("同步提交记录 %s 失败: %s", item.id, exc)
            self.synced.emit(report)
        except Exception as exc:  # noqa: BLE001
            logger.exception("后台同步失败")
            self.failed.emit(str(exc))
        finally:
            session.client.close()

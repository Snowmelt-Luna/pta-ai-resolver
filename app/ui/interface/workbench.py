"""Workbench: continue learning, overall progress, recent submissions and run queue."""

from __future__ import annotations

from datetime import datetime

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from app.core.events import bus
from app.core.pta.client import ProblemStore
from app.core.pta.models import Problem
from app.core.pta.sync import SetProgress, load_all_progress, overall_progress
from app.infra.db import connect
from app.ui.theme.theme_manager import theme_signals
from app.ui.theme.tokens import palette
from app.ui.widgets.components import (
    Card,
    ClickableRow,
    ElideLabel,
    EmptyState,
    FlatButton,
    MetricTile,
    PageHeader,
    PageScroll,
    ProgressBar,
    StatusPill,
    clear_layout,
    refresh_children,
    style_label,
)

_PILL: dict[str, tuple[str, str]] = {
    "ACCEPTED": ("accepted", "已通过"),
    "WRONG_ANSWER": ("wrong", "未通过"),
    "TIME_LIMIT_EXCEEDED": ("wrong", "超时"),
    "RUNTIME_ERROR": ("wrong", "运行错误"),
    "COMPILE_ERROR": ("wrong", "编译错误"),
    "MEMORY_LIMIT_EXCEEDED": ("wrong", "超限"),
    "PARTIAL_ACCEPTED": ("starred", "部分得分"),
    "PRESENTATION_ERROR": ("starred", "格式错误"),
    "JUDGING": ("accent", "判题中"),
    "SUBMITTED": ("accent", "已提交"),
}

_QUEUE_STATE: dict[str, tuple[str, str]] = {
    "done": ("√ 完成", "success"),
    "failed": ("× 未通过", "danger"),
    "running": ("● 解题中", "accent"),
    "queued": ("○ 排队", "text_tertiary"),
    "cancelled": ("– 已取消", "text_tertiary"),
}


def judge_pill(status: str) -> tuple[str, str]:
    text = (status or "").upper()
    if text in _PILL:
        return _PILL[text]
    if text in ("", "SAVED", "PENDING", "WAITING", "QUEUED"):
        return "unanswered", "已提交"
    return "unanswered", text[:6]


def parse_time(value: str) -> datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.astimezone().replace(tzinfo=None) if parsed.tzinfo else parsed
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text[:19], fmt)
        except ValueError:
            continue
    return None


def relative_time(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    moment = parse_time(text)
    if moment is None:
        return text[:16]
    delta = (datetime.now() - moment).total_seconds()
    if delta < 0:
        return text[5:16]
    if delta < 60:
        return "刚刚"
    if delta < 3600:
        return f"{int(delta // 60)} 分钟前"
    if delta < 86400:
        return f"{int(delta // 3600)} 小时前"
    if delta < 86400 * 2:
        return "昨天"
    return text[5:10]


def _status_word(item: dict) -> str:
    if item.get("exam_ended") or item.get("status") == "END":
        return "已结束"
    if item.get("status") == "PROCESSING":
        return "进行中"
    if item.get("status") == "PENDING":
        return "未开始"
    return "进行中"


class WorkbenchPage(QWidget):
    def __init__(self, coordinator, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.coordinator = coordinator
        self._label_by_problem: dict[str, str] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = PageScroll(self, margins=(28, 18, 28, 16), spacing=14)
        outer.addWidget(self.scroll)
        self.body = self.scroll.body

        self.header = PageHeader("工作台", "继续未完成的题目集")
        self.refresh_button = FlatButton("刷新数据", "secondary")
        self.refresh_button.clicked.connect(self._on_refresh)
        self.header.add_action(self.refresh_button)
        self.body.addWidget(self.header)

        metrics = QHBoxLayout()
        metrics.setSpacing(14)
        self.tile_accepted = MetricTile("已通过", "—", "")
        self.tile_attempted = MetricTile("已尝试", "—", "")
        self.tile_wrong = MetricTile("待修正", "—", "")
        self.tile_today = MetricTile("今日提交", "—", "")
        for tile in (self.tile_accepted, self.tile_attempted, self.tile_wrong, self.tile_today):
            metrics.addWidget(tile, 1)
        self.body.addLayout(metrics)

        cols = QHBoxLayout()
        cols.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(16)
        right = QVBoxLayout()
        right.setSpacing(16)
        cols.addLayout(left, 62)
        cols.addLayout(right, 38)
        self.body.addLayout(cols)
        self.body.addStretch(1)

        # ------------------------------------------------------- continue card
        self.continue_card = Card(padding=16)
        cc = self.continue_card.body
        cc.setSpacing(0)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.cont_eyebrow = QLabel("继续学习", self.continue_card)
        self.cont_pill = StatusPill("进行中", "accent", self.continue_card)
        top.addWidget(self.cont_eyebrow)
        top.addStretch(1)
        top.addWidget(self.cont_pill)
        cc.addLayout(top)
        cc.addSpacing(2)
        self.cont_set = QLabel("—", self.continue_card)
        cc.addWidget(self.cont_set)
        self.cont_sub = QLabel("—", self.continue_card)
        cc.addWidget(self.cont_sub)
        cc.addSpacing(12)
        self.cont_body = QWidget(self.continue_card)
        cont_body_layout = QVBoxLayout(self.cont_body)
        cont_body_layout.setContentsMargins(0, 0, 0, 0)
        cont_body_layout.setSpacing(0)
        self.cont_prog = ProgressBar(height=8)
        self.cont_pct = QLabel("0%", self.continue_card)
        self.cont_pct.setFixedWidth(44)
        self.cont_pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        prog_line = QHBoxLayout()
        prog_line.setSpacing(10)
        prog_line.addWidget(self.cont_prog, 1)
        prog_line.addWidget(self.cont_pct)
        cont_body_layout.addLayout(prog_line)
        cont_body_layout.addSpacing(8)
        self.cont_counts = QLabel("", self.continue_card)
        cont_body_layout.addWidget(self.cont_counts)
        cont_body_layout.addSpacing(12)

        self.next_box = QFrame(self.continue_card)
        self.next_box.setObjectName("nextBox")
        self.next_box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.next_layout = QHBoxLayout(self.next_box)
        self.next_layout.setContentsMargins(12, 8, 10, 8)
        self.next_layout.setSpacing(9)
        cont_body_layout.addWidget(self.next_box)
        cc.addWidget(self.cont_body)

        self.cont_empty = EmptyState(
            "还没有题目集",
            "登录 PTA 后会自动同步你的课程、作业与考试题目集；也可以立即手动同步。",
            "立即同步题库",
            self.continue_card,
            icon="sync",
            tone="accent",
            action=self._on_refresh,
        )
        cc.addWidget(self.cont_empty)
        self.cont_empty.setVisible(False)
        left.addWidget(self.continue_card)

        # ----------------------------------------------------------- sets card
        self.sets_card = Card(padding=16)
        sb = self.sets_card.body
        sb.setSpacing(0)
        s_head = QHBoxLayout()
        s_head.setSpacing(8)
        self.sets_eyebrow = QLabel("全部题目集", self.sets_card)
        self.sets_count_pill = StatusPill("0 个", "unanswered", self.sets_card)
        s_head.addWidget(self.sets_eyebrow)
        s_head.addWidget(self.sets_count_pill)
        s_head.addStretch(1)
        self.sets_open_button = FlatButton("打开题库", "ghost", self.sets_card, small=True)
        self.sets_open_button.clicked.connect(self._open_first_set)
        s_head.addWidget(self.sets_open_button)
        sb.addLayout(s_head)
        sb.addSpacing(4)
        self.sets_list = QVBoxLayout()
        self.sets_list.setSpacing(0)
        sb.addLayout(self.sets_list)
        self.sets_more = QLabel("", self.sets_card)
        sb.addWidget(self.sets_more)
        left.addWidget(self.sets_card)

        # --------------------------------------------------------- recent card
        self.recent_card = Card(padding=16)
        rb = self.recent_card.body
        rb.setSpacing(0)
        r_head = QHBoxLayout()
        r_head.setSpacing(8)
        self.recent_eyebrow = QLabel("最近提交", self.recent_card)
        self.recent_count = QLabel("", self.recent_card)
        r_head.addWidget(self.recent_eyebrow)
        r_head.addStretch(1)
        r_head.addWidget(self.recent_count)
        rb.addLayout(r_head)
        rb.addSpacing(4)
        self.recent_box = QVBoxLayout()
        self.recent_box.setSpacing(0)
        rb.addLayout(self.recent_box)
        right.addWidget(self.recent_card)

        # ---------------------------------------------------------- queue card
        self.queue_card = Card(padding=16)
        qb = self.queue_card.body
        qb.setSpacing(0)
        q_head = QHBoxLayout()
        q_head.setSpacing(8)
        self.queue_eyebrow = QLabel("运行队列", self.queue_card)
        self.queue_pill = StatusPill("空闲", "neutral", self.queue_card)
        q_head.addWidget(self.queue_eyebrow)
        q_head.addStretch(1)
        q_head.addWidget(self.queue_pill)
        qb.addLayout(q_head)
        qb.addSpacing(8)
        q_line = QHBoxLayout()
        q_line.setSpacing(10)
        self.queue_prog = ProgressBar(height=6)
        self.queue_count = QLabel("", self.queue_card)
        q_line.addWidget(self.queue_prog, 1)
        q_line.addWidget(self.queue_count)
        qb.addLayout(q_line)
        qb.addSpacing(8)
        self.queue_box = QVBoxLayout()
        self.queue_box.setSpacing(6)
        qb.addLayout(self.queue_box)
        right.addWidget(self.queue_card)

        self._wire()
        self._apply_theme()
        self.reload()

    # ----------------------------------------------------------------- wiring
    def _wire(self) -> None:
        bus.progress_changed.connect(self.reload)
        bus.problem_sets_loaded.connect(lambda _sets: self.reload())
        bus.session_changed.connect(lambda _ok: self.reload())
        theme_signals.changed.connect(self._apply_theme)
        self.coordinator.queue.changed.connect(self._fill_queue)

    def _on_refresh(self) -> None:
        window = self.window()
        starter = getattr(window, "_on_sync_clicked", None)
        if not callable(starter):
            starter = getattr(window, "start_sync", None)
        if callable(starter):
            starter()

    def _open_set(self, problem_set_id: str) -> None:
        opener = getattr(self.window(), "open_problem_set", None)
        if callable(opener):
            opener(problem_set_id)

    def _open_problem(self, problem_set_id: str, problem_id: str) -> None:
        opener = getattr(self.window(), "open_problem_set", None)
        if callable(opener):
            opener(problem_set_id, problem_id)

    def _open_first_set(self) -> None:
        with connect() as conn:
            row = conn.execute("SELECT id FROM problem_sets ORDER BY cached_at DESC LIMIT 1").fetchone()
        if row is not None:
            self._open_set(str(row["id"]))

    # ------------------------------------------------------------------ theme
    def _apply_theme(self) -> None:
        pal = palette()
        self.scroll.apply_theme()
        self.header.apply_theme()
        style_label(self.cont_eyebrow, color=pal.text_secondary, size=12, weight=600)
        style_label(self.cont_set, color=pal.text, size=17, weight=700)
        style_label(self.cont_sub, color=pal.text_tertiary, size=12)
        style_label(self.cont_pct, color=pal.text, size=13, weight=700)
        style_label(self.cont_counts, color=pal.text_secondary, size=12)
        style_label(self.sets_eyebrow, color=pal.text_secondary, size=12, weight=600)
        style_label(self.recent_eyebrow, color=pal.text_secondary, size=12, weight=600)
        style_label(self.queue_eyebrow, color=pal.text_secondary, size=12, weight=600)
        self.next_box.setStyleSheet(
            f"QFrame#nextBox {{ background: {pal.surface_alt}; border: 1px solid {pal.border}; "
            "border-radius: 8px; }"
        )
        refresh_children(self)
        self.reload()

    # ------------------------------------------------------------------- data
    def reload(self) -> None:
        with connect() as conn:
            sets = [dict(r) for r in conn.execute(
                "SELECT id, title, organization, kind, status, exam_ended, end_at "
                "FROM problem_sets "
                "ORDER BY CASE WHEN status = 'PROCESSING' THEN 0 ELSE 1 END, cached_at DESC"
            ).fetchall()]
            recent = [dict(r) for r in conn.execute(
                "SELECT s.status, s.score, s.submitted_at, "
                "p.id AS pid, p.problem_set_id AS psid, p.label AS plabel, p.title AS ptitle "
                "FROM submissions s LEFT JOIN problems p ON p.id = s.problem_set_problem_id "
                "WHERE s.is_preview = 0 ORDER BY s.submitted_at DESC, s.rowid DESC LIMIT 6"
            ).fetchall()]
            total_sub = conn.execute(
                "SELECT COUNT(*) FROM submissions WHERE is_preview = 0"
            ).fetchone()[0]
            today = datetime.now().strftime("%Y-%m-%d")
            today_sub = conn.execute(
                "SELECT COUNT(*) FROM submissions WHERE is_preview = 0 "
                "AND substr(submitted_at, 1, 10) = ?", (today,)
            ).fetchone()[0]

        progress_items = load_all_progress()
        overall = overall_progress(progress_items)
        by_set = {item.problem_set_id: item for item in progress_items}

        self.tile_accepted.set_value(
            str(overall.accepted),
            f"全部 {overall.total} 题 · {int(overall.percent * 100)}% 完成" if overall.total else "尚未同步题目",
        )
        self.tile_attempted.set_value(str(overall.attempted), f"含未通过 {overall.wrong} 题")
        self.tile_wrong.set_value(str(overall.wrong), "尚未满分 · 可在题库筛选")
        self.tile_today.set_value(str(today_sub), f"累计 {total_sub} 条判题记录")

        self._fill_continue(sets, by_set)
        self._fill_sets(sets, by_set)
        self._fill_recent(recent)
        self._fill_queue()

    # ------------------------------------------------------------- continue UI
    def _fill_continue(self, sets: list[dict], by_set: dict[str, SetProgress]) -> None:
        pal = palette()
        current = None
        for item in sets:
            prog = by_set.get(item["id"])
            if prog and prog.total and not prog.is_complete:
                current = item
                break
        if current is None and sets:
            current = sets[0]

        if current is None:
            self.cont_set.setVisible(False)
            self.cont_sub.setVisible(False)
            self.cont_body.setVisible(False)
            self.cont_empty.setVisible(True)
            self.cont_pill.set_tone("unanswered", "未同步")
            self.cont_prog.set_value(0)
            self.cont_pct.setText("0%")
            self.cont_counts.setText("")
            self._fill_next(None, None)
            return

        self.cont_set.setVisible(True)
        self.cont_sub.setVisible(True)
        self.cont_body.setVisible(True)
        self.cont_empty.setVisible(False)
        prog = by_set.get(current["id"]) or SetProgress(current["id"], current.get("title") or "")
        status = _status_word(current)
        tone_kind = "accent" if status == "进行中" else ("unanswered" if status == "已结束" else "neutral")
        self.cont_pill.set_tone(tone_kind, status)
        self.cont_set.setText(current.get("title") or current["id"])
        bits = []
        if current.get("organization"):
            bits.append(current["organization"])
        if current.get("end_at"):
            bits.append(f"截止 {str(current['end_at'])[5:10]}")
        bits.append(f"共 {prog.total} 题")
        self.cont_sub.setText(" · ".join(bits))
        self.cont_prog.set_color(pal.success if prog.is_complete else None)
        self.cont_prog.set_value(prog.percent)
        self.cont_pct.setText(f"{int(prog.percent * 100)}%")
        self.cont_counts.setText(
            f'<span style="color:{pal.text_secondary};">已通过 '
            f'<b style="color:{pal.success};">{prog.accepted}</b></span>'
            f'<span style="color:{pal.text_tertiary};"> · </span>'
            f'<span style="color:{pal.text_secondary};">未通过 '
            f'<b style="color:{pal.danger};">{prog.wrong}</b></span>'
            f'<span style="color:{pal.text_tertiary};"> · </span>'
            f'<span style="color:{pal.text_secondary};">未作答 '
            f'<b style="color:{pal.text};">{prog.unanswered}</b></span>'
        )

        problems = ProblemStore.load_problems(current["id"])
        target = next(
            (p for p in problems if p.problem_status in ("PROBLEM_NO_ANSWER", "", "NO_PROBLEM_STATUS")), None
        )
        if target is None:
            target = next((p for p in problems if p.problem_status != "PROBLEM_ACCEPTED"), None)
        self._fill_next(current if target else None, target)

    def _fill_next(self, set_item: dict | None, problem: Problem | None) -> None:
        pal = palette()
        clear_layout(self.next_layout)
        if problem is None or set_item is None:
            done_label = QLabel("当前题目集已全部通过" if set_item is not None else "还没有可做的题目")
            style_label(done_label, color=pal.text_secondary, size=13, weight=600)
            self.next_layout.addWidget(done_label)
            self.next_layout.addStretch(1)
            if set_item is not None:
                button = FlatButton("打开题库", "secondary", self.next_box)
                button.clicked.connect(lambda: self._open_set(set_item["id"]))
                self.next_layout.addWidget(button)
            return
        eyebrow = QLabel("下一题", self.next_box)
        style_label(eyebrow, color=pal.text_secondary, size=12, weight=600)
        label = QLabel(problem.label or "", self.next_box)
        style_label(label, color=pal.accent, size=12, weight=700, mono=True)
        title = ElideLabel(problem.title or problem.id, self.next_box)
        style_label(title, color=pal.text, size=13, weight=600)
        score = QLabel(f"{problem.score:g} 分" if problem.score else "", self.next_box)
        style_label(score, color=pal.text_tertiary, size=12)
        button = FlatButton("继续做题", "primary", self.next_box)
        button.clicked.connect(lambda: self._open_problem(set_item["id"], problem.id))
        self.next_layout.addWidget(eyebrow)
        self.next_layout.addWidget(label)
        self.next_layout.addWidget(title, 1)
        self.next_layout.addWidget(score)
        self.next_layout.addWidget(button)

    # ----------------------------------------------------------------- sets UI
    def _fill_sets(self, sets: list[dict], by_set: dict[str, SetProgress]) -> None:
        pal = palette()
        clear_layout(self.sets_list)
        self.sets_count_pill.set_tone("unanswered", f"{len(sets)} 个")
        self.sets_open_button.setVisible(bool(sets))
        visible = sets[:5]
        for item in visible:
            self.sets_list.addWidget(self._set_row(item, by_set.get(item["id"])))
        remaining = len(sets) - len(visible)
        self.sets_more.setText(f"还有 {remaining} 个题目集…" if remaining > 0 else "")
        self.sets_more.setVisible(remaining > 0)
        style_label(self.sets_more, color=pal.text_tertiary, size=12)

        if not sets:
            empty = EmptyState(
                "尚未同步题目集",
                "点击「刷新数据」，或登录 PTA 后自动同步课程、作业与考试题目集。",
                "刷新数据",
                self.sets_card,
                icon="layers",
                compact=True,
                action=self._on_refresh,
            )
            self.sets_list.addWidget(empty)
            empty.show()

    def _set_row(self, item: dict, prog: SetProgress | None) -> ClickableRow:
        pal = palette()
        row = ClickableRow()
        row.setFixedHeight(46)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(2, 0, 8, 0)
        layout.setSpacing(12)

        total = prog.total if prog else 0
        accepted = prog.accepted if prog else 0
        percent = prog.percent if prog else 0.0
        complete = bool(prog and prog.total and prog.is_complete)
        doing = bool(prog and prog.attempted and not complete)
        color = pal.success if complete else (pal.accent if doing else pal.border_strong)

        bar = QFrame(row)
        bar.setFixedSize(3, 30)
        bar.setStyleSheet(f"background: {color}; border: none; border-radius: 1px;")

        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(0)
        name_label = QLabel(item.get("title") or item["id"], row)
        style_label(name_label, color=pal.text, size=13, weight=600)
        meta_bits = [_status_word(item)]
        if item.get("end_at"):
            meta_bits.append(f"截止 {str(item['end_at'])[5:10]}")
        elif item.get("organization"):
            meta_bits.append(str(item["organization"]))
        meta_label = QLabel(" · ".join(meta_bits), row)
        style_label(meta_label, color=pal.text_tertiary, size=11)
        texts.addStretch(1)
        texts.addWidget(name_label)
        texts.addWidget(meta_label)
        texts.addStretch(1)

        progress = ProgressBar(height=6)
        progress.setFixedWidth(150)
        progress.set_value(percent)
        progress.set_color(pal.success if complete else None)

        count_label = QLabel(f"{accepted} / {total}", row)
        style_label(count_label, color=pal.text_secondary, size=12)
        count_label.setFixedWidth(58)
        count_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        pct_label = QLabel(f"{int(percent * 100)}%", row)
        style_label(pct_label, color=pal.text, size=12, weight=600)
        pct_label.setFixedWidth(42)
        pct_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        layout.addWidget(bar)
        layout.addLayout(texts, 1)
        layout.addWidget(progress)
        layout.addWidget(count_label)
        layout.addWidget(pct_label)
        row.clicked.connect(lambda sid=item["id"]: self._open_set(sid))
        return row

    # --------------------------------------------------------------- recent UI
    def _fill_recent(self, rows: list[dict]) -> None:
        pal = palette()
        clear_layout(self.recent_box)
        self.recent_count.setText(f"最近 {len(rows)} 条" if rows else "")
        style_label(self.recent_count, color=pal.text_tertiary, size=11)
        if not rows:
            empty = EmptyState(
                "还没有提交记录",
                "解题并提交后，最近的结果与判题状态会显示在这里。",
                parent=self.recent_card,
                icon="inbox",
                compact=True,
            )
            self.recent_box.addWidget(empty)
            empty.show()
            return
        for record in rows:
            self.recent_box.addWidget(self._recent_row(record))

    def _recent_row(self, record: dict) -> ClickableRow:
        pal = palette()
        row = ClickableRow()
        row.setFixedHeight(34)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(8)
        kind, text = judge_pill(record.get("status") or "")
        pill = StatusPill(text, kind, row)
        pill.setFixedHeight(20)
        pill_holder = QWidget(row)
        pill_layout = QHBoxLayout(pill_holder)
        pill_layout.setContentsMargins(0, 0, 0, 0)
        pill_layout.setSpacing(0)
        pill_layout.addWidget(pill, 0, Qt.AlignmentFlag.AlignLeft)
        pill_holder.setFixedWidth(62)
        label_text = (record.get("plabel") or "").strip()
        title_text = f"{label_text} {record.get('ptitle') or ''}".strip() or "（题目已不在缓存中）"
        title = ElideLabel(title_text, row)
        style_label(title, color=pal.text, size=12)
        time_label = QLabel(relative_time(record.get("submitted_at") or ""), row)
        style_label(time_label, color=pal.text_tertiary, size=11)
        score = record.get("score")
        score_label = QLabel(f"{score:g}" if score is not None else "", row)
        style_label(score_label, color=pal.text, size=12, weight=600)
        score_label.setFixedWidth(32)
        score_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(pill_holder)
        layout.addWidget(title, 1)
        layout.addWidget(time_label)
        layout.addWidget(score_label)
        psid, pid = record.get("psid"), record.get("pid")
        if psid and pid:
            row.clicked.connect(lambda s=psid, p=pid: self._open_problem(s, p))
        return row

    # ---------------------------------------------------------------- queue UI
    def _fill_queue(self) -> None:
        pal = palette()
        queue = self.coordinator.queue
        entries = queue.entries()
        clear_layout(self.queue_box)
        self.queue_prog.setVisible(bool(entries))
        self.queue_count.setVisible(bool(entries))
        if not entries:
            self.queue_pill.set_tone("neutral", "空闲")
            self.queue_prog.set_value(0)
            self.queue_count.setText("")
            style_label(self.queue_count, color=pal.text_tertiary, size=11)
            empty = EmptyState(
                "队列空闲",
                "批量解题时，这里会显示每道题的实时进度。",
                parent=self.queue_card,
                icon="list",
                compact=True,
            )
            self.queue_box.addWidget(empty)
            empty.show()
            return
        finished, total, _running = queue.counts()
        active = queue.active()
        self.queue_pill.set_tone("accent" if active else "accepted", "运行中" if active else "已完成")
        self.queue_prog.set_value(finished / total if total else 0)
        self.queue_count.setText(f"{finished} / {total} 完成")
        style_label(self.queue_count, color=pal.text_tertiary, size=11)
        for entry in entries[:4]:
            self.queue_box.addWidget(self._queue_row(entry))
        remaining = len(entries) - 4
        if remaining > 0:
            more = QLabel(f"还有 {remaining} 题…")
            style_label(more, color=pal.text_tertiary, size=11)
            self.queue_box.addWidget(more)

    def _queue_row(self, entry) -> QFrame:
        pal = palette()
        text, color_key = _QUEUE_STATE.get(entry.state, ("○ 排队", "text_tertiary"))
        if entry.state == "done" and entry.status in ("AC", "UNVERIFIED", "GENERATED"):
            text = "√ 已生成 · 待提交"
            color_key = "accent"
        elif entry.state == "done" and entry.status == "ACCEPTED":
            text = "√ 判题通过"
        elif entry.state == "done" and entry.status == "AC_SUBMITTED":
            text = "√ 已提交 · 待判题"
        elif entry.state == "done" and entry.status == "OBJECTIVE_SAVED":
            text = "√ 客观题已写入"
        if entry.state == "failed" and entry.status:
            status_text = {
                "SAMPLE_FAILED": "样例未通过",
                "COMPILE_ERROR": "编译错误",
                "PROVIDER_ERROR": "模型失败",
                "UNSUPPORTED": "不支持",
                "INTERNAL_ERROR": "内部错误",
            }.get(entry.status, entry.status)
            text = f"× {status_text}"
        color = {
            "success": pal.success,
            "danger": pal.danger,
            "accent": pal.accent,
            "text_tertiary": pal.text_tertiary,
        }.get(color_key, pal.text_tertiary)
        box = QFrame()
        box.setObjectName("queueRow")
        box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        box.setStyleSheet(
            f"QFrame#queueRow {{ background: {pal.surface_alt}; border: 1px solid {pal.border}; "
            "border-radius: 8px; }"
        )
        layout = QHBoxLayout(box)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(8)
        title = ElideLabel(entry.title or entry.problem_id, box)
        style_label(title, color=pal.text, size=12)
        state_label = QLabel(text, box)
        style_label(state_label, color=color, size=12, weight=600)
        layout.addWidget(title, 1)
        layout.addWidget(state_label)
        return box

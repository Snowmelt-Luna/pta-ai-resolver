"""Right-hand judge panel: status, score, test-case table, failure diffs and logs."""

from __future__ import annotations

from dataclasses import dataclass, field

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.core.pta.models import JudgeResult
from app.core.pta.runner import DebugOutcome
from app.core.solver.loop import SolveResult
from app.ui.theme.tokens import RADIUS_LG, RADIUS_MD, RADIUS_SM, palette, scrollbar_qss
from app.ui.widgets.components import (
    EmptyState,
    FlatButton,
    MonoBlock,
    StatusPill,
    refresh_children,
    style_label,
)

_PILL_KIND = {
    "ok": "accepted",
    "bad": "wrong",
    "warn": "starred",
    "neutral": "neutral",
    "accent": "accent",
    "info": "info",
}
_VIEW_KIND = {
    "idle": "neutral",
    "running": "accent",
    "ok": "accepted",
    "bad": "wrong",
    "warn": "starred",
    "neutral": "neutral",
}


@dataclass
class CaseView:
    name: str = ""
    tone: str = "neutral"
    text: str = ""
    time_text: str = ""
    input_text: str = ""
    expected: str = ""
    actual: str = ""
    detail: str = ""


@dataclass
class JudgeView:
    kind: str = "idle"
    pill: str = "空闲"
    title: str = "尚未运行"
    meta: str = ""
    detail: str = ""
    cases: list[CaseView] = field(default_factory=list)
    failing: list[CaseView] = field(default_factory=list)
    compile_log: str = ""
    stdout: str = ""
    stderr: str = ""


# ----------------------------------------------------------------- conversions
_STATUS_VIEW: dict[str, tuple[str, str, str]] = {
    "ACCEPTED": ("ok", "已通过", "Accepted"),
    "WRONG_ANSWER": ("bad", "未通过", "答案错误"),
    "COMPILE_ERROR": ("bad", "未通过", "编译错误"),
    "RUNTIME_ERROR": ("bad", "未通过", "运行错误"),
    "TIME_LIMIT_EXCEEDED": ("bad", "未通过", "超时"),
    "MEMORY_LIMIT_EXCEEDED": ("bad", "未通过", "内存超限"),
    "PARTIAL_ACCEPTED": ("warn", "部分得分", "部分通过"),
    "PRESENTATION_ERROR": ("warn", "未通过", "格式错误"),
    "OUTPUT_LIMIT_EXCEEDED": ("bad", "未通过", "输出超限"),
    "NON_ZERO_EXIT_CODE": ("bad", "未通过", "非零退出"),
    "SEGMENTATION_FAULT": ("bad", "未通过", "段错误"),
    "MULTIPLE_ERROR": ("bad", "未通过", "多处错误"),
    "NEUTRAL": ("ok", "调试完成", "调试完成"),
}


def _case_tone(result: str) -> tuple[str, str]:
    text = (result or "").upper()
    if text in ("AC", "ACCEPTED", "NEUTRAL", ""):
        return "ok", "通过"
    if text in ("WA", "WRONG_ANSWER"):
        return "bad", "答案错误"
    if text in ("RE", "RUNTIME_ERROR", "SEGMENTATION_FAULT", "NON_ZERO_EXIT_CODE"):
        return "bad", "运行错误"
    if text in ("TLE", "TIME_LIMIT_EXCEEDED"):
        return "bad", "超时"
    if text in ("MLE", "MEMORY_LIMIT_EXCEEDED"):
        return "warn", "内存超限"
    if text in ("CE", "COMPILE_ERROR"):
        return "bad", "编译错误"
    return "warn", text or "未通过"


def _fmt_memory(num_bytes: int) -> str:
    if num_bytes <= 0:
        return ""
    if num_bytes >= 1024 * 1024:
        return f"{num_bytes / 1024 / 1024:.1f} MB"
    return f"{num_bytes / 1024:.0f} KB"


def _fmt_time(seconds: float) -> str:
    if seconds <= 0:
        return ""
    return f"{seconds * 1000:.0f} ms"


def view_from_judge(result: JudgeResult, full_score: float | None = None) -> JudgeView:
    status = (result.status or "").upper()
    kind, pill, title = _STATUS_VIEW.get(
        status, ("warn", status or "—", status or "未知状态")
    )
    compile_log = "" if result.compile.success else (result.compile.log or result.compile.error)
    if compile_log:
        kind, pill, title = "bad", "未通过", "编译错误"

    meta: list[str] = []
    if result.score is not None:
        meta.append(
            f"{result.score:g} / {full_score:g} 分" if full_score else f"{result.score:g} 分"
        )
    if result.time_sec:
        meta.append(_fmt_time(result.time_sec))
    if result.memory_bytes:
        meta.append(_fmt_memory(result.memory_bytes))

    cases: list[CaseView] = []
    failing: list[CaseView] = []
    sample_no = test_no = 0
    for case in result.cases:
        ctone, ctext = _case_tone(case.result)
        if case.is_public:
            sample_no += 1
            name = f"样例 {sample_no}"
        else:
            test_no += 1
            name = f"测试点 {test_no}"
        row = CaseView(name=name, tone=ctone, text=ctext, time_text=_fmt_time(case.time_sec))
        cases.append(row)
        if ctone != "ok":
            detail = case.error or case.stderr or ""
            if not detail and case.exceed:
                detail = f"超出限制：{case.exceed}"
            failing.append(CaseView(
                name=name, tone=ctone, text=ctext, time_text=row.time_text,
                actual=case.stdout if case.shown else "",
                detail=detail,
            ))

    detail = ""
    if not cases and not compile_log:
        detail = "判题尚未完成或平台未返回用例明细" if result.is_final else "正在判题…"
    return JudgeView(
        kind=kind, pill=pill, title=title, meta=" · ".join(meta), detail=detail,
        cases=cases, failing=failing, compile_log=compile_log,
    )


_SOLVE_VIEW: dict[str, tuple[str, str, str]] = {
    "AC": ("ok", "样例通过", "样例全部通过（未提交）"),
    "AC_SUBMITTED": ("ok", "已提交", "已提交到 PTA，等待判题"),
    "ACCEPTED": ("ok", "已通过", "PTA 全部评测通过"),
    "UNVERIFIED": ("warn", "未验证", "题面无样例，未做在线验证"),
    "SAMPLE_FAILED": ("bad", "未通过", "样例未通过"),
    "COMPILE_ERROR": ("bad", "未通过", "编译错误"),
    "PROVIDER_ERROR": ("bad", "已中断", "模型调用失败"),
    "BAD_FORMAT": ("bad", "格式错误", "模型输出格式异常"),
    "GENERATED": ("ok", "已生成", "答案已生成（未写入）"),
    "OBJECTIVE_SAVED": ("ok", "已写入", "客观题答案已写入 PTA"),
    "OBJECTIVE_WRITE_FAILED": ("bad", "写入失败", "客观题答案写入 PTA 失败"),
    "SUBMIT_FAILED": ("bad", "提交失败", "自动提交到 PTA 失败"),
    "TIMEOUT": ("warn", "超时", "等待在线调试超时"),
    "ENV_ERROR": ("bad", "错误", "请求失败"),
    "INTERNAL_ERROR": ("bad", "错误", "任务内部错误"),
    "CANCELLED": ("neutral", "已取消", "任务已取消"),
    "UNSUPPORTED": ("warn", "不支持", "该题型暂不支持"),
}


def view_from_solve(result: SolveResult) -> JudgeView:
    status = (result.status or "").upper()
    kind, pill, title = _SOLVE_VIEW.get(status, ("warn", status or "—", status or "未知结果"))
    cases: list[CaseView] = []
    failing: list[CaseView] = []
    for index, item in enumerate(result.cases or []):
        ctone, ctext = _case_tone(str(item.get("status") or ""))
        name = str(item.get("name") or f"样例 {index + 1}")
        elapsed = float(item.get("elapsed_ms") or 0)
        row = CaseView(
            name=name, tone=ctone, text=ctext,
            time_text=f"{elapsed:.0f} ms" if elapsed > 0 else "",
        )
        cases.append(row)
        if ctone != "ok":
            failing.append(CaseView(
                name=name, tone=ctone, text=ctext, time_text=row.time_text,
                expected=str(item.get("expected") or ""),
                actual=str(item.get("actual") or ""),
                detail=str(item.get("stderr") or ""),
            ))

    meta: list[str] = []
    if cases:
        passed = sum(1 for c in cases if c.tone == "ok")
        meta.append(f"{len(cases)} 个样例 · {passed} 个通过")
    if result.attempts:
        meta.append(f"{result.attempts} 轮")
    compile_log = result.compile_log or ""
    title_text = f"{title} · PTA 在线调试" if status == "AC" else title
    return JudgeView(
        kind=kind, pill=pill, title=title_text, meta=" · ".join(meta),
        detail=result.detail if not cases and not compile_log else "",
        cases=cases, failing=failing, compile_log=compile_log,
    )


def view_from_debug(outcome: DebugOutcome, test_input: str = "", expected: str = "") -> JudgeView:
    status = (outcome.status or "").upper()
    if outcome.ok:
        kind, pill, title = "ok", "AC", "调试通过"
    elif status == "COMPILE_ERROR":
        kind, pill, title = "bad", "CE", "编译错误"
    elif status in ("WA", "RE", "TLE", "MLE"):
        kind = "bad"
        pill = status
        title = {"WA": "答案错误", "RE": "运行错误", "TLE": "超时", "MLE": "内存超限"}[status]
    elif status == "ENV_ERROR":
        kind, pill, title = "bad", "错误", "调试请求失败"
    else:
        kind, pill, title = "warn", status or "—", outcome.detail or "调试未通过"

    meta: list[str] = []
    if outcome.time_sec:
        meta.append(_fmt_time(outcome.time_sec))
    if outcome.memory_bytes:
        meta.append(_fmt_memory(outcome.memory_bytes))

    failing: list[CaseView] = []
    if not outcome.ok and status != "COMPILE_ERROR":
        failing.append(CaseView(
            name="自定义输入", tone=kind if kind != "ok" else "bad",
            text="未通过", input_text=test_input,
            expected=expected, actual=outcome.stdout,
            detail=outcome.stderr or outcome.detail,
        ))
    detail = "" if failing or meta or outcome.compile_log else (outcome.detail or "")
    return JudgeView(
        kind=kind, pill=pill, title=title, meta=" · ".join(meta), detail=detail,
        failing=failing, compile_log=outcome.compile_log or "",
        stdout=outcome.stdout if not failing else "",
        stderr=outcome.stderr if not failing else "",
    )


# -------------------------------------------------------------------- widgets
class _Field(QWidget):
    """Label + monospaced block used inside failure diffs."""

    def __init__(self, label: str, text: str, tone: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        self._tone = tone
        self.title_label = QLabel(label, self)
        self.block = MonoBlock(text or "（空）", self)
        layout.addWidget(self.title_label)
        layout.addWidget(self.block)
        self.apply_theme()

    def apply_theme(self) -> None:
        pal = palette()
        style_label(self.title_label, color=pal.text_tertiary, size=11)
        if self._tone == "bad":
            self.block.set_tone(pal.danger)
        elif self._tone == "ok":
            self.block.set_tone(pal.success)
        else:
            self.block.set_tone(None)


class _CaseRow(QFrame):
    def __init__(self, case: CaseView, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(9, 4, 9, 4)
        layout.setSpacing(8)
        self.name_label = QLabel(case.name, self)
        self.pill = StatusPill(case.text, _PILL_KIND.get(case.tone, "neutral"), self)
        self.pill.setFixedHeight(20)
        self.time_label = QLabel(case.time_text, self)
        layout.addWidget(self.name_label)
        layout.addStretch(1)
        layout.addWidget(self.pill)
        layout.addWidget(self.time_label)
        self.apply_theme()

    def apply_theme(self) -> None:
        pal = palette()
        self.setStyleSheet(
            f"_CaseRow {{ background: {pal.surface_alt}; border: none; border-radius: {RADIUS_SM}px; }}"
        )
        style_label(self.name_label, color=pal.text_secondary, size=12)
        style_label(self.time_label, color=pal.text_tertiary, size=11)
        self.pill.apply_theme()


class _FailureBlock(QFrame):
    def __init__(self, case: CaseView, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 9, 10, 9)
        layout.setSpacing(7)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.name_label = QLabel(case.name, self)
        self.pill = StatusPill(case.text, _PILL_KIND.get(case.tone, "neutral"), self)
        head.addWidget(self.name_label)
        head.addStretch(1)
        head.addWidget(self.pill)
        layout.addLayout(head)

        if case.input_text:
            layout.addWidget(_Field("失败用例输入", case.input_text, "", self))
        if case.expected or case.actual:
            two = QHBoxLayout()
            two.setSpacing(8)
            if case.expected:
                two.addWidget(_Field("期望输出", case.expected, "ok", self), 1)
            if case.actual:
                two.addWidget(_Field("实际输出", case.actual, "bad", self), 1)
            layout.addLayout(two)
        if case.detail:
            layout.addWidget(_Field("错误信息", case.detail, "bad", self))
        if not (case.input_text or case.expected or case.actual or case.detail):
            note = QLabel(
                "平台未公开该测试点的输入与输出；可对照题面与样例自查边界情况，或修改代码后重新提交。", self
            )
            note.setWordWrap(True)
            note.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            self._note = note
            layout.addWidget(note)
        else:
            self._note = None
        self.apply_theme()

    def apply_theme(self) -> None:
        pal = palette()
        self.setStyleSheet(
            f"_FailureBlock {{ background: {pal.surface_alt}; border: 1px solid {pal.border}; "
            f"border-radius: {RADIUS_MD}px; }}"
        )
        style_label(self.name_label, color=pal.text, size=12, weight=600)
        self.pill.apply_theme()
        if getattr(self, "_note", None) is not None:
            style_label(self._note, color=pal.text_tertiary, size=12, wrap=True)
        refresh_children(self)


class JudgePanel(QFrame):
    repair_requested = pyqtSignal(str)  # concatenated failure feedback

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 13, 14, 12)
        outer.setSpacing(9)

        head = QHBoxLayout()
        head.setSpacing(9)
        self.pill = StatusPill("空闲", "neutral", self)
        self.title_label = QLabel("尚未运行", self)
        self.meta_label = QLabel("", self)
        head.addWidget(self.pill)
        head.addWidget(self.title_label)
        head.addStretch(1)
        head.addWidget(self.meta_label)
        outer.addLayout(head)

        self.detail_label = QLabel("", self)
        self.detail_label.setWordWrap(True)
        self.detail_label.setVisible(False)
        outer.addWidget(self.detail_label)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.items = QWidget()
        self.items.setObjectName("judgeItems")
        self.items_layout = QVBoxLayout(self.items)
        self.items_layout.setContentsMargins(0, 0, 0, 0)
        self.items_layout.setSpacing(8)
        self.scroll.setWidget(self.items)
        outer.addWidget(self.scroll, 1)

        self._view = JudgeView()
        self.set_view(self._view)
        self.apply_theme()

    # ---------------------------------------------------------------- public
    def set_view(self, view: JudgeView) -> None:
        self._view = view
        self.pill.set_tone(_VIEW_KIND.get(view.kind, "neutral"), view.pill)
        self.title_label.setText(view.title)
        self.meta_label.setText(view.meta)
        self.meta_label.setVisible(bool(view.meta))
        self.detail_label.setText(view.detail)
        self.detail_label.setVisible(bool(view.detail))
        self._rebuild(view)

    def current_view(self) -> JudgeView:
        return self._view

    # ---------------------------------------------------------------- layout
    def _clear(self) -> None:
        while self.items_layout.count():
            item = self.items_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    def _empty(self, title: str, hint: str, icon: str = "terminal") -> None:
        state = EmptyState(title, hint, icon=icon, compact=True)
        state.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.items_layout.addWidget(state)
        self.items_layout.addStretch(1)

    def _section(self, title: str, text: str, tone_color: str | None = None) -> None:
        pal = palette()
        label = QLabel(title)
        style_label(label, color=pal.text_tertiary, size=11)
        self.items_layout.addWidget(label)
        self.items_layout.addWidget(MonoBlock(text or "（空）", tone_color=tone_color))

    def _rebuild(self, view: JudgeView) -> None:
        self._clear()
        if view.kind == "idle":
            self._empty(
                view.title or "尚未运行",
                view.detail or "点击「解题」生成代码，或「在线调试」「提交到 PTA」查看判题结果",
                icon="terminal",
            )
            return
        if view.kind == "running" and not view.cases and not view.failing and not view.stdout:
            self._empty(view.title or "正在处理", view.detail or "结果会自动显示在这里", icon="spark")
            return
        if view.failing:
            for case in view.failing:
                self.items_layout.addWidget(_FailureBlock(case))
            for case in view.cases:
                if case.tone == "ok":
                    self.items_layout.addWidget(_CaseRow(case))
        else:
            for case in view.cases:
                self.items_layout.addWidget(_CaseRow(case))
        if view.compile_log:
            self._section("编译输出", view.compile_log, palette().danger)
        if view.stdout:
            self._section("标准输出", view.stdout)
        if view.stderr:
            self._section("标准错误", view.stderr, palette().danger)
        if view.failing:
            feedback = "\n".join(
                f"{c.name} [{c.text}]"
                + (f" 期望={c.expected!r} 实际={c.actual!r}" if c.expected or c.actual else "")
                + (f" 错误={c.detail}" if c.detail else "")
                for c in view.failing
            ).strip()
            repair = FlatButton("按此反馈修复代码", "secondary", self.items, small=True)
            repair.clicked.connect(lambda _=False, text=feedback: self.repair_requested.emit(text))
            self.items_layout.addWidget(repair)
        self.items_layout.addStretch(1)

    # ----------------------------------------------------------------- theme
    def apply_theme(self) -> None:
        pal = palette()
        self.setStyleSheet(
            f"JudgePanel {{ background: {pal.surface}; border: 1px solid {pal.border}; "
            f"border-radius: {RADIUS_LG}px; }}"
        )
        style_label(self.title_label, color=pal.text, size=13, weight=700)
        style_label(self.meta_label, color=pal.text_secondary, size=11)
        style_label(self.detail_label, color=pal.text_secondary, size=12, wrap=True)
        self.pill.apply_theme()

        self.scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QWidget#judgeItems { background: transparent; }"
            + scrollbar_qss()
        )
        viewport = self.scroll.viewport()
        viewport.setAutoFillBackground(True)
        view_palette = viewport.palette()
        view_palette.setColor(QPalette.ColorRole.Window, QColor(pal.surface))
        viewport.setPalette(view_palette)
        refresh_children(self)
        # Empty-state labels are plain QLabels; rebuild them so their colours follow the theme.
        self.set_view(self._view)

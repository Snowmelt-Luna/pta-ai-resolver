"""Render PTA problem statements (a Markdown subset) into themed HTML for QTextBrowser."""

from __future__ import annotations

import html
import re

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QFont, QImage
from PyQt6.QtWidgets import QFrame, QSizePolicy, QStackedWidget, QTextBrowser, QVBoxLayout, QWidget

from app.core.pta.image_cache import ensure_cached, is_cached, resolve_url
from app.core.pta.image_refs import extract_image_urls
from app.core.pta.models import Problem
from app.core.tasks import run_async
from app.ui.theme.tokens import (
    FONT_MONO_STACK,
    FONT_UI,
    RADIUS_LG,
    palette,
    scrollbar_qss,
)
from app.ui.widgets.components import EmptyState

_FENCE_RE = re.compile(r"```[ \t]*([A-Za-z0-9_+-]*)[ \t]*\n(.*?)```", re.DOTALL)
_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)")
_HEADING_RE = re.compile(r"^(#{1,6})[ \t]*(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)
_SECTION_RE = re.compile(
    r"^(输入样例|输出样例|样例输入|样例输出|输入格式|输出格式|提示|说明|注意|输入|输出)"
    r"[ \t]*[0-9一二三四五六七八九十]*[ \t]*[:：]?[ \t]*$",
    re.MULTILINE,
)
_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_BOLD_RE = re.compile(r"\*\*([^*\n]+)\*\*")
_BULLET_RE = re.compile(r"^[ \t]*[-*][ \t]+")

_BLOCK = "\x01{}\x01"
_INLINE = "\x02{}\x02"
_BLOCK_LINE_RE = re.compile(r"^\x01(\d+)\x01$")
_BLOCK_TOKEN_RE = re.compile(r"\x01(\d+)\x01")
_INLINE_TOKEN_RE = re.compile(r"\x02(\d+)\x02")


def _image_block(alt: str, ref: str, pal) -> str:
    url = resolve_url(ref)
    path = is_cached(url)
    if path is None:
        return (
            f'<span style="color:{pal.text_tertiary};">[图片：{html.escape(alt or ref)}]</span>'
        )
    width_attr = ""
    image = QImage(str(path))
    if not image.isNull() and image.width() > 520:
        width_attr = ' width="520"'
    return (
        f'<div style="margin:10px 0;"><img src="{path.as_uri()}"{width_attr} '
        f'alt="{html.escape(alt)}"/></div>'
    )


def render_markdown(content: str, pal=None) -> str:
    """Convert a PTA statement body to HTML fragments; never double-escapes markup."""
    pal = pal or palette()
    text = (content or "").replace("\r\n", "\n").replace("\r", "\n")
    blocks: list[str] = []
    inlines: list[str] = []

    def stash_block(fragment: str) -> str:
        blocks.append(fragment)
        return _BLOCK.format(len(blocks) - 1)

    def stash_inline(fragment: str) -> str:
        inlines.append(fragment)
        return _INLINE.format(len(inlines) - 1)

    mono = f"font-family:{FONT_MONO_STACK};"

    def _fence(match: re.Match[str]) -> str:
        code = html.escape(match.group(2).rstrip("\n"))
        return stash_block(
            f'<pre style="margin:8px 0; padding:8px 10px; background-color:{pal.code_bg}; '
            f'color:{pal.text}; {mono} font-size:12px; white-space:pre-wrap;">{code}</pre>'
        )

    text = _FENCE_RE.sub(_fence, text)
    text = _IMAGE_RE.sub(lambda m: stash_block(_image_block(m.group(1), m.group(2), pal)), text)

    def _heading(match: re.Match[str]) -> str:
        title = html.escape(match.group(2).strip().rstrip(":："))
        return stash_block(
            f'<div style="margin:14px 0 4px; font-size:13px; font-weight:700; '
            f'color:{pal.text};">{title}</div>'
        )

    text = _HEADING_RE.sub(_heading, text)

    def _section(match: re.Match[str]) -> str:
        title = html.escape(match.group(1))
        return stash_block(
            f'<div style="margin:14px 0 4px; font-size:13px; font-weight:700; '
            f'color:{pal.text};">{title}</div>'
        )

    text = _SECTION_RE.sub(_section, text)

    def _inline_code(match: re.Match[str]) -> str:
        code = html.escape(match.group(1))
        return stash_inline(
            f'<code style="background-color:{pal.surface_alt}; color:{pal.text}; {mono} '
            f'font-size:12px;">{code}</code>'
        )

    text = _INLINE_CODE_RE.sub(_inline_code, text)
    text = html.escape(text)
    text = _BOLD_RE.sub(lambda m: f"<b>{m.group(1)}</b>", text)
    text = _BULLET_RE.sub("• ", text)

    def _restore_inline(fragment: str) -> str:
        for _ in range(3):
            updated = _INLINE_TOKEN_RE.sub(lambda m: inlines[int(m.group(1))], fragment)
            if updated == fragment:
                break
            fragment = updated
        return fragment

    out: list[str] = []
    paragraph: list[str] = []

    def flush() -> None:
        if not paragraph:
            return
        body = "<br/>".join(paragraph)
        body = _BLOCK_TOKEN_RE.sub(lambda m: blocks[int(m.group(1))], body)
        out.append(
            f'<p style="margin:0 0 10px; font-size:13px; line-height:1.75; '
            f'color:{pal.text};">{_restore_inline(body)}</p>'
        )
        paragraph.clear()

    for chunk in re.split(r"\n[ \t]*\n", text):
        for raw_line in chunk.split("\n"):
            match = _BLOCK_LINE_RE.match(raw_line.strip())
            if match:
                flush()
                out.append(blocks[int(match.group(1))])
            elif raw_line.strip():
                paragraph.append(raw_line)
            else:
                flush()
    flush()
    return "".join(out)


def render_problem_page(problem: Problem, status_text: str = "") -> str:
    pal = palette()
    title = f"{problem.label} {problem.title}".strip() or problem.id
    meta: list[str] = []
    if problem.score:
        meta.append(f"{problem.score:g} 分")
    if problem.time_limit_ms:
        meta.append(f"时间限制 {problem.time_limit_ms} ms")
    if problem.memory_limit_kb:
        mb = problem.memory_limit_kb // 1024 or problem.memory_limit_kb
        unit = "MB" if problem.memory_limit_kb >= 1024 else "KB"
        meta.append(f"内存限制 {mb} {unit}")
    if problem.submit_count:
        rate = int(problem.accept_count * 100 / problem.submit_count)
        meta.append(f"通过率 {rate}%")
    if status_text:
        meta.append(status_text)
    meta_html = f' <span style="color:{pal.text_tertiary};">·</span> '.join(html.escape(m) for m in meta)
    head = (
        f'<div style="font-size:19px; font-weight:700; color:{pal.text}; '
        f'font-family:\'{FONT_UI}\'; letter-spacing:-0.2px;">{html.escape(title)}</div>'
        f'<div style="margin-top:6px; font-size:12px; color:{pal.text_secondary};">{meta_html}</div>'
        f'<div style="margin-top:12px; margin-bottom:12px; height:1px; '
        f'background-color:{pal.border};"></div>'
    )
    return f'<div style="font-family:\'{FONT_UI}\';">{head}{render_markdown(problem.content, pal)}</div>'


class StatementView(QWidget):
    """Card that shows either the rendered statement or an illustrated empty state."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(0)

        self.stack = QStackedWidget(self)
        self.stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")

        self.browser = QTextBrowser(self.stack)
        self._last_problem: Problem | None = None
        self._last_status = ""
        self._render_seq = 0
        self.browser.setFrameShape(QFrame.Shape.NoFrame)
        self.browser.setOpenLinks(False)
        self.browser.setOpenExternalLinks(False)
        self.browser.anchorClicked.connect(self._on_anchor)
        self.browser.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.browser.setFont(QFont(FONT_UI, 10))
        self.browser.document().setDocumentMargin(0)
        self.browser.viewport().setAutoFillBackground(False)

        self.empty = EmptyState(
            "请选择题目",
            "从左侧题目列表中选择一道题，即可在这里查看题面、样例与图片。",
            parent=self.stack,
            icon="file",
        )
        self.empty.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.stack.addWidget(self.browser)
        self.stack.addWidget(self.empty)
        outer.addWidget(self.stack)
        self.show_message("请选择题目", "从左侧题目列表中选择一道题，即可在这里查看题面、样例与图片。", icon="file")
        self.apply_theme()

    def _on_anchor(self, url: QUrl) -> None:
        if url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)

    def show_problem(self, problem: Problem, status_text: str = "") -> None:
        self._last_problem = problem
        self._last_status = status_text
        self._render_seq += 1
        seq = self._render_seq
        self.browser.setHtml(render_problem_page(problem, status_text))
        self.browser.verticalScrollBar().setValue(0)
        self.stack.setCurrentWidget(self.browser)
        urls = [url for url in extract_image_urls(problem.content) if is_cached(url) is None]
        if urls:
            run_async(
                lambda: [ensure_cached(url) for url in urls[:6]],
                on_done=lambda _result: self._on_images_ready(seq),
            )

    def _on_images_ready(self, seq: int) -> None:
        problem = self._last_problem
        if seq != self._render_seq or problem is None:
            return
        self.browser.setHtml(render_problem_page(problem, self._last_status))

    def show_message(self, title: str, hint: str = "", icon: str = "file",
                     action_text: str = "", on_action=None) -> None:
        self.empty.set_message(title, hint, icon=icon)
        self.empty.set_action(action_text, on_action)
        self.stack.setCurrentWidget(self.empty)

    def apply_theme(self) -> None:
        pal = palette()
        self.setStyleSheet(
            f"StatementView {{ background: {pal.surface}; border: 1px solid {pal.border}; "
            f"border-radius: {RADIUS_LG}px; }}"
            f"QTextBrowser {{ background: transparent; border: none; color: {pal.text}; "
            f"selection-background-color: {pal.selection}; selection-color: {pal.text}; }}"
            + scrollbar_qss()
        )
        self.browser.viewport().setAutoFillBackground(False)
        self.empty.apply_theme()

"""Render PTA problem statements as readable HTML.

PTA statements use a constrained Markdown subset:
  - ``### 标题`` section headings
  - fenced code blocks (```in / ```out / plain)
  - inline code with backticks
  - images ``![alt](~/1)`` or ``![alt](~/uuid.jpg)``
  - LaTeX-ish ``$$...$$`` formulas (rendered as inline monospace spans)

Every generated HTML fragment is stashed behind a placeholder *before* the
remaining prose is escaped, so rich fragments are never double-escaped.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

from app.core.pta.image_cache import ensure_cached, resolve_url
from app.ui.theme.tokens import palette

_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
_FENCE_RE = re.compile(r"```([a-zA-Z]*)\n(.*?)```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_HEADING_RE = re.compile(r"^###\s*(.+)$", re.MULTILINE)
_FORMULA_RE = re.compile(r"\$\$(.+?)\$\$", re.DOTALL)
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")

_MONO = "Cascadia Mono, Consolas, monospace"
_PLACEHOLDER = "\u0001{}\u0001"
_PLACEHOLDER_RE = re.compile(r"\u0001(\d+)\u0001")


def _image_tag(alt: str, ref: str) -> str:
    url = resolve_url(ref)
    cached: Path | None = ensure_cached(url)
    src = cached.as_uri() if cached is not None else url
    return (
        f'<div style="margin:8px 0;"><img src="{src}" alt="{html.escape(alt)}" '
        f'style="max-width:100%;border-radius:8px;"/></div>'
    )


def render_statement(content: str) -> str:
    """Convert raw PTA statement Markdown to self-contained HTML."""
    pal = palette()
    text = content or ""
    fragments: list[str] = []
    blocks: list[int] = []

    def stash(fragment: str, block: bool = False) -> str:
        fragments.append(fragment)
        index = len(fragments) - 1
        if block:
            blocks.append(index)
        return _PLACEHOLDER.format(index)

    # 1) Fenced code blocks first so their content is never touched by inline rules.
    def _fence(match: re.Match[str]) -> str:
        lang = (match.group(1) or "").lower()
        code = match.group(2).rstrip("\n")
        label = {"in": "输入样例", "out": "输出样例"}.get(lang, "")
        header = (
            f'<div style="font-size:11px;color:{pal.text_tertiary};margin:0 0 4px 2px;">{label}</div>'
            if label else ""
        )
        body = (
            f'<pre style="margin:0;padding:10px 12px;background:{pal.code_bg};'
            f'border:1px solid {pal.border};border-radius:8px;white-space:pre-wrap;'
            f'font-family:{_MONO};font-size:12px;color:{pal.text};">{html.escape(code)}</pre>'
        )
        return stash(f'<div style="margin:8px 0;">{header}{body}</div>', block=True)

    text = _FENCE_RE.sub(_fence, text)

    # 2) Images
    text = _IMAGE_RE.sub(lambda m: stash(_image_tag(m.group(1), m.group(2)), block=True), text)

    # 3) Section headings
    def _heading(match: re.Match[str]) -> str:
        title = match.group(1).strip().rstrip(":：")
        return stash(
            f'<div style="font-size:13px;font-weight:600;color:{pal.text};'
            f'margin:14px 0 4px;">{html.escape(title)}</div>',
            block=True,
        )

    text = _HEADING_RE.sub(_heading, text)

    # 4) Inline formulas and inline code (stashed so they stay literal)
    text = _FORMULA_RE.sub(
        lambda m: stash(
            f'<span style="font-family:{_MONO};background:{pal.code_bg};'
            f'padding:1px 5px;border-radius:4px;">{html.escape(m.group(1).strip())}</span>'
        ),
        text,
    )
    text = _INLINE_CODE_RE.sub(
        lambda m: stash(
            f'<code style="font-family:{_MONO};background:{pal.code_bg};'
            f'padding:1px 5px;border-radius:4px;">{html.escape(m.group(1))}</code>'
        ),
        text,
    )

    # 5) Escape remaining prose, apply bold, restore line breaks as paragraphs
    escaped = html.escape(text)
    escaped = _BOLD_RE.sub(lambda m: f"<b>{m.group(1)}</b>", escaped)
    escaped = escaped.replace("\r\n", "\n")
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", escaped) if p.strip()]

    block_indices = set(blocks)
    parts: list[str] = []
    for paragraph in paragraphs:
        single = _PLACEHOLDER_RE.fullmatch(paragraph)
        if single and int(single.group(1)) in block_indices:
            parts.append(fragments[int(single.group(1))])
        else:
            parts.append(
                f'<p style="margin:0 0 10px;">{paragraph.replace(chr(10), "<br/>")}</p>'
            )
    body = "".join(parts)
    body = f'<div style="font-size:13px;line-height:1.75;color:{pal.text};">{body}</div>'

    # 6) Restore inline fragments (repeat until stable because stashes can nest)
    def _restore(match: re.Match[str]) -> str:
        return fragments[int(match.group(1))]

    for _ in range(3):
        restored = _PLACEHOLDER_RE.sub(_restore, body)
        if restored == body:
            break
        body = restored
    return body


def render_objective_statement(content: str, choices: list[str]) -> str:
    """Statement plus option list for objective problems."""
    pal = palette()
    body = render_statement(content)
    if not choices:
        return body
    rows = "".join(
        f'<div style="padding:6px 10px;margin:4px 0;background:{pal.surface_alt};'
        f'border:1px solid {pal.border};border-radius:8px;font-size:13px;color:{pal.text};">'
        f"{html.escape(choice)}</div>"
        for choice in choices
    )
    return body + f'<div style="margin-top:10px;">{rows}</div>'

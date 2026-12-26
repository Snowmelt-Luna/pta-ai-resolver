"""Code editor: QPlainTextEdit with a line-number gutter and lightweight highlighting."""

from __future__ import annotations

import re

from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QSyntaxHighlighter, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import QPlainTextEdit, QTextEdit, QWidget

from app.ui.theme.tokens import FONT_MONO, isDarkTheme, palette

_PY_KEYWORDS = {
    "False", "None", "True", "and", "as", "assert", "async", "await", "break", "class",
    "continue", "def", "del", "elif", "else", "except", "finally", "for", "from", "global",
    "if", "import", "in", "is", "lambda", "nonlocal", "not", "or", "pass", "raise",
    "return", "try", "while", "with", "yield",
}
_CPP_KEYWORDS = {
    "int", "long", "short", "char", "float", "double", "void", "bool", "const", "static",
    "if", "else", "for", "while", "do", "return", "break", "continue", "struct", "class",
    "public", "private", "protected", "using", "namespace", "std", "include", "define",
    "true", "false", "auto", "switch", "case", "default", "vector", "string", "cin", "cout",
}


class _CodeHighlighter(QSyntaxHighlighter):
    def __init__(self, document, language: str = "PYTHON3") -> None:
        super().__init__(document)
        self.language = language.upper()
        self._refresh()

    def set_language(self, language: str) -> None:
        self.language = language.upper()
        self._refresh()
        self.rehighlight()

    def _refresh(self) -> None:
        pal = palette()
        self.keyword_fmt = QTextCharFormat()
        self.keyword_fmt.setForeground(QColor(pal.accent))
        self.keyword_fmt.setFontWeight(QFont.Weight.DemiBold)

        self.string_fmt = QTextCharFormat()
        self.string_fmt.setForeground(QColor(pal.success))

        self.comment_fmt = QTextCharFormat()
        self.comment_fmt.setForeground(QColor(pal.text_tertiary))
        self.comment_fmt.setFontItalic(True)

        self.number_fmt = QTextCharFormat()
        self.number_fmt.setForeground(QColor(pal.warning))

        self.func_fmt = QTextCharFormat()
        self.func_fmt.setForeground(QColor(pal.info))

        keywords = _CPP_KEYWORDS if self.language in {"GXX", "G++", "CPP"} else _PY_KEYWORDS
        self._keyword_re = re.compile(r"\b(" + "|".join(sorted(keywords, key=len, reverse=True)) + r")\b")
        self._string_re = re.compile(r"\"([^\"\\]|\\.)*\"|'([^'\\]|\\.)*'")
        self._comment_re = re.compile(r"#[^\n]*" if self.language == "PYTHON3" else r"//[^\n]*")
        self._number_re = re.compile(r"\b\d+(\.\d+)?\b")
        self._func_re = re.compile(r"\b[A-Za-z_]\w*(?=\s*\()")

    def highlightBlock(self, text: str) -> None:  # noqa: N802 - Qt API
        for regex, fmt in (
            (self._string_re, self.string_fmt),
            (self._comment_re, self.comment_fmt),
            (self._keyword_re, self.keyword_fmt),
            (self._number_re, self.number_fmt),
            (self._func_re, self.func_fmt),
        ):
            for match in regex.finditer(text):
                start, end = match.span(1 if match.lastindex else 0)
                self.setFormat(start, end - start, fmt)


class _LineNumberArea(QWidget):
    def __init__(self, editor: "CodeEditor") -> None:
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self) -> QSize:  # type: ignore[override]
        return QSize(self.editor.line_number_width(), 0)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        self.editor.paint_line_numbers(event)


class CodeEditor(QPlainTextEdit):
    """Plain-text code editor with gutter, tab expansion and current-line highlight."""

    def __init__(self, parent: QWidget | None = None, language: str = "PYTHON3") -> None:
        super().__init__(parent)
        self._language = language.upper()
        self.setFont(QFont(FONT_MONO, 10))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setTabStopDistance(4 * self.fontMetrics().horizontalAdvance(" "))
        self.setFrameShape(QPlainTextEdit.Shape.NoFrame)
        self.setPlaceholderText("AI 生成的代码会显示在这里，可直接编辑后提交。")

        self.gutter = _LineNumberArea(self)
        self.blockCountChanged.connect(self._update_gutter_width)
        self.updateRequest.connect(self._update_gutter)  # type: ignore[arg-type]
        self.cursorPositionChanged.connect(self._highlight_current_line)
        self.highlighter = _CodeHighlighter(self.document(), self._language)
        self._update_gutter_width()
        self._highlight_current_line()
        self.apply_theme()

    # --- theme -----------------------------------------------------------
    def apply_theme(self) -> None:
        pal = palette()
        self.setStyleSheet(
            f"QPlainTextEdit {{ background: {pal.code_bg}; color: {pal.text}; "
            f"border: none; selection-background-color: {pal.selection}; "
            f"selection-color: {pal.text}; padding: 8px 0 8px 6px; }}"
        )
        self.highlighter._refresh()
        self.highlighter.rehighlight()
        self._highlight_current_line()
        self.gutter.update()

    def set_language(self, language: str) -> None:
        self._language = language.upper()
        self.highlighter.set_language(self._language)

    # --- gutter ----------------------------------------------------------
    def line_number_width(self) -> int:
        digits = max(2, len(str(max(1, self.blockCount()))))
        return 14 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_gutter_width(self) -> None:
        self.setViewportMargins(self.line_number_width(), 0, 0, 0)

    def _update_gutter(self, rect: QRect, dy: int) -> None:
        if dy:
            self.gutter.scroll(0, dy)
        else:
            self.gutter.update(0, rect.y(), self.gutter.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_gutter_width()

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        cr = self.contentsRect()
        self.gutter.setGeometry(QRect(cr.left(), cr.top(), self.line_number_width(), cr.height()))

    def paint_line_numbers(self, event) -> None:
        pal = palette()
        painter = QPainter(self.gutter)
        painter.fillRect(event.rect(), QColor(pal.code_bg))
        block = self.firstVisibleBlock()
        number = block.blockNumber()
        top = int(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + int(self.blockBoundingRect(block).height())
        current = self.textCursor().blockNumber()
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                color = QColor(pal.accent if number == current else pal.text_tertiary)
                painter.setPen(color)
                painter.setFont(QFont(FONT_MONO, 9))
                painter.drawText(
                    0, top, self.gutter.width() - 8, self.fontMetrics().height(),
                    Qt.AlignmentFlag.AlignRight, str(number + 1),
                )
            block = block.next()
            top = bottom
            bottom = top + int(self.blockBoundingRect(block).height())
            number += 1

    def _highlight_current_line(self) -> None:
        pal = palette()
        selection = self.textCursor()
        selection.clearSelection()
        selection.movePosition(QTextCursor.MoveOperation.StartOfLine)
        selection.movePosition(QTextCursor.MoveOperation.EndOfLine, QTextCursor.MoveMode.KeepAnchor)
        extra = QTextEdit.ExtraSelection()
        # QTextEdit extra selections ignore alpha, so use an opaque, theme-appropriate tint.
        extra.format.setBackground(QColor(pal.current_line))
        extra.cursor = selection
        self.setExtraSelections([extra])

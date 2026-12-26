"""Code editor: monospaced QPlainTextEdit with a line-number gutter, current-line
highlight and a lightweight multi-language syntax highlighter."""

from __future__ import annotations

from PyQt6.QtCore import QRect, QRegularExpression, QSize, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPalette,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
)
from PyQt6.QtWidgets import QFrame, QPlainTextEdit, QTextEdit, QWidget

from app.ui.theme.tokens import FONT_MONO, palette, scrollbar_qss, syntax_palette

_KEYWORDS = (
    "def|class|return|if|elif|else|for|while|break|continue|pass|import|from|as|with|try|except|"
    "finally|raise|lambda|yield|global|nonlocal|assert|del|in|is|not|and|or|None|True|False|"
    "int|long|short|char|double|float|void|bool|struct|union|enum|const|static|unsigned|signed|"
    "switch|case|default|goto|sizeof|typedef|extern|register|volatile|inline|public|private|"
    "protected|package|interface|extends|implements|new|this|super|final|abstract|throws|"
    "func|defer|go|chan|map|range|type|var|package|fn|let|mut|pub|use|mod|impl|trait|match|"
    "auto|template|namespace|using|operator|virtual|friend|explicit|mutable|catch|throw|"
    "println|printf|scanf|std|stdin|stdout"
)
_BUILTINS = "print|input|len|range|str|int|float|list|dict|set|tuple|sum|max|min|sorted|enumerate|zip|abs|open|append|format|split|strip"

_MULTILINE_COMMENT = r"/\*.*?\*/"


class _Highlighter(QSyntaxHighlighter):
    def __init__(self, document) -> None:
        super().__init__(document)
        self._rules: list[tuple[QRegularExpression, QTextCharFormat]] = []
        self._build()

    def _build(self) -> None:
        pal = syntax_palette()

        def add(pattern: str, color: str, bold: bool = False, italic: bool = False) -> None:
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            if bold:
                fmt.setFontWeight(QFont.Weight.DemiBold)
            if italic:
                fmt.setFontItalic(True)
            self._rules.append((QRegularExpression(pattern), fmt))

        add(r"\b(?:" + _KEYWORDS + r")\b", pal.keyword, bold=True)
        add(r"\b(?:" + _BUILTINS + r")\b", pal.builtin)
        add(r"\b\d+(?:\.\d+)?\b", pal.number)
        add(r'"(?:\\.|[^"\\\n])*"', pal.string)
        add(r"'(?:\\.|[^'\\\n])*'", pal.string)
        add(r"#[^\n]*", pal.comment, italic=True)
        add(r"//[^\n]*", pal.comment, italic=True)
        add(_MULTILINE_COMMENT, pal.comment, italic=True)

    def refresh(self) -> None:
        self._rules.clear()
        self._build()
        self.rehighlight()

    def highlightBlock(self, text: str) -> None:  # noqa: N802
        # Multi-line block comments (C / C++ / Java) tracked through block state.
        self.setCurrentBlockState(0)
        start = 0
        if self.previousBlockState() == 1:
            end = text.find("*/")
            if end < 0:
                self.setCurrentBlockState(1)
                self._apply_range(0, len(text), "comment")
                return
            self._apply_range(0, end + 2, "comment")
            start = end + 2
        pattern = QRegularExpression(r"/\*.*?\*/")
        while True:
            match = pattern.match(text, start)
            if not match.hasMatch():
                break
            self._apply_range(match.capturedStart(), match.capturedLength(), "comment")
            start = match.capturedEnd()
        open_pos = text.find("/*", start)
        if open_pos >= 0 and text.find("*/", open_pos + 2) < 0:
            self.setCurrentBlockState(1)
            self._apply_range(open_pos, len(text) - open_pos, "comment")

        for regex, fmt in self._rules:
            it = regex.globalMatch(text)
            while it.hasNext():
                match = it.next()
                self.setFormat(match.capturedStart(), match.capturedLength(), fmt)

    def _apply_range(self, start: int, length: int, role: str) -> None:
        pal = syntax_palette()
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(pal.comment))
        fmt.setFontItalic(True)
        self.setFormat(start, length, fmt)


class _LineNumberArea(QWidget):
    def __init__(self, editor: "CodeEditor") -> None:
        super().__init__(editor)
        self._editor = editor

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self._editor.line_number_width(), 0)

    def paintEvent(self, event) -> None:  # noqa: N802
        self._editor.paint_line_numbers(event)


class CodeEditor(QPlainTextEdit):
    def __init__(self, parent: QWidget | None = None, read_only: bool = False) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setReadOnly(read_only)
        font = QFont(FONT_MONO, 10)
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.setFont(font)
        self.setTabStopDistance(4 * self.fontMetrics().horizontalAdvance(" "))
        self.setPlaceholderText("点击「解题」生成代码，或在此手写代码…")
        self._highlighter = _Highlighter(self.document())
        self._area = _LineNumberArea(self)
        self.blockCountChanged.connect(self._update_margin)
        self.updateRequest.connect(self._update_area)
        self.cursorPositionChanged.connect(self._highlight_current_line)
        self._update_margin()
        self.apply_theme()

    # ------------------------------------------------------------ geometry
    def line_number_width(self) -> int:
        digits = max(2, len(str(max(1, self.blockCount()))))
        return 18 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_margin(self, _count: int = 0) -> None:
        self.setViewportMargins(self.line_number_width(), 0, 0, 0)

    def _update_area(self, rect: QRect, dy: int) -> None:
        if dy:
            self._area.scroll(0, dy)
        else:
            self._area.update(0, rect.y(), self._area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_margin()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        rect = self.contentsRect()
        self._area.setGeometry(QRect(rect.left(), rect.top(), self.line_number_width(), rect.height()))

    def paint_line_numbers(self, event) -> None:
        pal = palette()
        painter = QPainter(self._area)
        painter.fillRect(event.rect(), QColor(pal.code_bg))
        block = self.firstVisibleBlock()
        number = block.blockNumber()
        top = int(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + int(self.blockBoundingRect(block).height())
        painter.setFont(self.font())
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                painter.setPen(QColor(pal.text_tertiary))
                painter.drawText(
                    0, top, self._area.width() - 10, self.fontMetrics().height(),
                    Qt.AlignmentFlag.AlignRight, str(number + 1),
                )
            block = block.next()
            top = bottom
            bottom = top + int(self.blockBoundingRect(block).height())
            number += 1
        painter.end()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if self.document().isEmpty() and not self.isReadOnly():
            text = self.placeholderText()
            if text:
                pal = palette()
                painter = QPainter(self.viewport())
                painter.setPen(QColor(pal.text_tertiary))
                painter.setFont(self.font())
                margin = self.viewportMargins().left()
                offset = int(self.document().documentMargin()) + margin + 6
                painter.drawText(
                    offset + 6, self.fontMetrics().ascent() + 12, text,
                )
                painter.end()

    # --------------------------------------------------------------- theme
    def _highlight_current_line(self) -> None:
        if self.isReadOnly():
            self.setExtraSelections([])
            return
        pal = palette()
        selection = QTextEdit.ExtraSelection()
        selection.format.setBackground(QColor(pal.current_line))
        selection.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        cursor = self.textCursor()
        cursor.clearSelection()
        selection.cursor = cursor
        self.setExtraSelections([selection])

    def apply_theme(self) -> None:
        pal = palette()
        self.setStyleSheet(
            f"CodeEditor {{ background: {pal.code_bg}; color: {pal.text}; border: none; "
            f"selection-background-color: {pal.selection}; selection-color: {pal.text}; "
            "padding: 8px 0 6px 0; }"
            + scrollbar_qss()
        )
        palette_obj = self.palette()
        palette_obj.setColor(QPalette.ColorRole.PlaceholderText, QColor(pal.text_tertiary))
        self.setPalette(palette_obj)
        self._highlighter.refresh()
        self._highlight_current_line()
        self._area.update()

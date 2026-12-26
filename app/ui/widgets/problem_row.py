"""Problem list row widget with status dot, title, score and star toggle."""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from app.core.pta.models import Problem
from app.ui.theme.tokens import FONT_UI, RADIUS_MD, palette, status_style


class _StarButton(QWidget):
    """Paints a small star; clickable to toggle favourite."""

    clicked = pyqtSignal()

    def __init__(self, starred: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._starred = starred
        self._hover = False
        self.setFixedSize(20, 20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("取消收藏" if starred else "收藏此题")

    def set_starred(self, starred: bool) -> None:
        self._starred = starred
        self.setToolTip("取消收藏" if starred else "收藏此题")
        self.update()

    def enterEvent(self, event) -> None:  # type: ignore[override]
        self._hover = True
        self.update()

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        pal = palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._starred:
            color = QColor("#F59E0B")
        elif self._hover:
            color = QColor(pal.text_secondary)
        else:
            color = QColor(pal.border_strong)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        cx, cy, r = 10.0, 10.0, 6.0
        import math
        points = []
        for i in range(10):
            radius = r if i % 2 == 0 else r * 0.44
            angle = -math.pi / 2 + i * math.pi / 5
            points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
        from PyQt6.QtCore import QPointF
        painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in points]))


class ProblemRow(QFrame):
    """A single selectable row in the problem list."""

    clicked = pyqtSignal(str)
    star_toggled = pyqtSignal(str, bool)
    check_toggled = pyqtSignal(str, bool)

    def __init__(self, problem: Problem, state: str, selected: bool = False,
                 checked: bool = False, extra_tests: int = 0,
                 last_score: float | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.problem = problem
        self._state = state
        self._selected = selected
        self._checked = checked
        self._last_score = last_score
        self._extra_tests = extra_tests
        self._hover = False
        self.setObjectName("problemRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(46)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 6, 0)
        layout.setSpacing(8)

        self.checkbox = _CheckBox(checked, self)
        self.checkbox.clicked.connect(self._on_check_clicked)
        layout.addWidget(self.checkbox)

        self.dot = _StatusDot(state, self)
        layout.addWidget(self.dot)

        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(0)
        self._full_title = problem.title or problem.id
        self.title_label = QLabel(self._full_title, self)
        self.title_label.setFont(QFont(FONT_UI, 9))
        self.title_label.setWordWrap(False)
        self.title_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.title_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        texts.addWidget(self.title_label)
        meta = QLabel(self._meta_text(), self)
        meta.setFont(QFont(FONT_UI, 8))
        self.meta_label = meta
        texts.addWidget(meta)
        layout.addLayout(texts, 1)

        self.star = _StarButton(problem.starred, self)
        self.star.clicked.connect(self._on_star_clicked)
        layout.addWidget(self.star)

        self.setToolTip(self._full_title)
        self._elide_title()
        self.apply_theme()

    def _elide_title(self) -> None:
        from PyQt6.QtGui import QFontMetrics

        available = self.width() - 96
        if available <= 20:
            return
        metrics = QFontMetrics(self.title_label.font())
        self.title_label.setText(
            metrics.elidedText(self._full_title, Qt.TextElideMode.ElideRight, available)
        )

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._elide_title()

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self._elide_title()

    def _meta_text(self) -> str:
        parts = []
        if self.problem.score:
            if self._last_score is not None and self._state != "unattempted":
                parts.append(f"{self._last_score:g}/{self.problem.score:g} 分")
            else:
                parts.append(f"{self.problem.score:g} 分")
        if self._extra_tests:
            parts.append(f"+{self._extra_tests} 用例")
        if not parts:
            parts.append({
                "PROGRAMMING": "编程题",
                "MULTIPLE_CHOICE": "单选题",
                "MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER": "多选题",
                "TRUE_OR_FALSE": "判断题",
                "FILL_IN_THE_BLANK": "填空题",
            }.get(self.problem.problem_type.value, "题目"))
        return " · ".join(parts)

    def _on_check_clicked(self) -> None:
        self._checked = not self._checked
        self.checkbox.set_checked(self._checked)
        self.check_toggled.emit(self.problem.id, self._checked)

    def _on_star_clicked(self) -> None:
        new_value = not self.problem.starred
        self.problem.starred = new_value
        self.star.set_starred(new_value)
        self.star_toggled.emit(self.problem.id, new_value)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.problem.id)

    def enterEvent(self, event) -> None:  # type: ignore[override]
        self._hover = True
        self.apply_theme()

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        self._hover = False
        self.apply_theme()

    def set_selected(self, selected: bool) -> None:
        if self._selected != selected:
            self._selected = selected
            self.apply_theme()

    def set_checked(self, checked: bool) -> None:
        self._checked = checked
        self.checkbox.set_checked(checked)

    def refresh_state(self, state: str, last_score: float | None) -> None:
        self._state = state
        self._last_score = last_score
        self.dot.set_state(state)
        self.meta_label.setText(self._meta_text())

    def apply_theme(self) -> None:
        pal = palette()
        if self._selected:
            bg = pal.selection
            border = "transparent"
        elif self._hover:
            bg = pal.hover
            border = "transparent"
        else:
            bg = "transparent"
            border = "transparent"
        self.setStyleSheet(
            f"QFrame#problemRow {{ background: {bg}; border: 1px solid {border}; "
            f"border-radius: {RADIUS_MD}px; }}"
        )
        self.title_label.setStyleSheet(
            f"color: {pal.text}; background: transparent; font-weight: "
            f"{'600' if self._selected else '400'};"
        )
        self.meta_label.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")


class _StatusDot(QWidget):
    def __init__(self, state: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = state
        self.setFixedSize(8, 8)

    def set_state(self, state: str) -> None:
        self._state = state
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        pal = palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        _label, fg, _bg = status_style(self._state)
        color = QColor(fg)
        if self._state == "unattempted":
            color = QColor(pal.border_strong)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(1, 1, 6, 6)


class _CheckBox(QWidget):
    """Custom 16px checkbox: avoids platform style clashes with QSS."""

    clicked = pyqtSignal()

    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._checked = checked
        self._hover = False
        self.setFixedSize(18, 18)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_checked(self, checked: bool) -> None:
        self._checked = checked
        self.update()

    def enterEvent(self, event) -> None:  # type: ignore[override]
        self._hover = True
        self.update()

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        pal = palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        if self._checked:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(pal.accent))
            painter.drawRoundedRect(rect, 4, 4)
            pen = QPen(QColor("#FFFFFF"), 1.8)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawLine(4, 9, 7, 12)
            painter.drawLine(7, 12, 13, 5)
        else:
            pen = QPen(QColor(pal.border_strong if not self._hover else pal.text_secondary), 1.2)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), 4, 4)

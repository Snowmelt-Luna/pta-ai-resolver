"""First-run onboarding tour: a dimmed overlay with a four-step guide.

Shown once on first launch (persisted as ``settings.onboarding_done``) and can be
reopened any time from the account menu or the settings page.
"""

from __future__ import annotations

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.ui.theme.tokens import palette
from app.ui.widgets.components import FlatButton, style_label
from app.ui.widgets.glyphs import IconBadge, paint_glyph

STEPS: list[dict] = [
    {
        "icon": "spark",
        "eyebrow": "欢迎使用",
        "title": "把刷题时间，留给真正的思考",
        "subtitle": "PTA AI Resolver 用云端大模型生成代码，并直接在你的 PTA 账号里完成在线调试与判题验证。",
        "bullets": [
            ("spark", "云端 AI 解题", "DeepSeek、通义千问、Kimi、OpenAI 等任意兼容接口，一键切换。"),
            ("shield", "PTA 在线调试", "在平台评测机上运行，不计分、不写提交记录，与正式评测同环境。"),
            ("bolt", "批量并发队列", "勾选多道题并发解题，底部队列条实时展示每道题的进度。"),
        ],
    },
    {
        "icon": "user",
        "eyebrow": "第 1 步",
        "title": "登录 PTA 账号",
        "subtitle": "首次启动会自动弹出内置登录窗口，完成登录后立即同步题库与做题进度。",
        "bullets": [
            ("user", "官方登录页", "账号密码、短信验证码、微信扫码均可，凭证只在本机使用。"),
            ("key", "加密保存会话", "Cookie 经 Windows DPAPI 加密存储，不会上传到任何第三方。"),
            ("sync", "自动同步", "题目集、题目状态、官方提交记录与完成度实时更新。"),
        ],
    },
    {
        "icon": "key",
        "eyebrow": "第 2 步",
        "title": "配置云端模型",
        "subtitle": "进入「设置 → 模型与连接」，选择预设或自定义 OpenAI 兼容接口，并填入 API Key。",
        "bullets": [
            ("compass", "选择服务商", "DeepSeek、通义千问、Kimi、OpenAI 预设自动填充地址与模型名称。"),
            ("check", "测试连接", "点击「测试连接」确认密钥与网络可用，再点击保存设置。"),
            ("file", "视觉题面", "支持图片输入的模型可以直接读取含图题目。"),
        ],
    },
    {
        "icon": "terminal",
        "eyebrow": "第 3 步",
        "title": "开始解题与提交",
        "subtitle": "题库采用三栏布局：左侧筛选与多选，中间题面，右侧代码编辑器与判题结果。",
        "bullets": [
            ("bolt", "解题", "点击「解题」自动生成代码并在线调试验证，可在编辑器中继续修改。"),
            ("terminal", "在线调试 / 提交", "调试不计分；确认无误后提交到 PTA 获取正式判题结果。"),
            ("history", "随时回顾", "工作台查看进度与最近提交，记录页查看完整判题历史与统计。"),
        ],
    },
]


class _BrandPane(QWidget):
    """Gradient side panel with brand mark and decorative shapes."""

    def __init__(self, version: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._version = version
        self.setFixedWidth(300)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, _event) -> None:  # noqa: N802
        pal = palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        radius = 17.0
        rounded = QPainterPath()
        rounded.addRoundedRect(rect, radius, radius)
        # Square off the right side (it butts against the content pane) so only the left
        # corners stay rounded; uniting avoids manual arc math and its corner-notch bug.
        right_half = QPainterPath()
        right_half.addRect(QRectF(rect.center().x(), rect.top(), rect.width() / 2.0, rect.height()))
        path = rounded.united(right_half)

        gradient = QLinearGradient(0.0, 0.0, float(self.width()), float(self.height()))
        gradient.setColorAt(0.0, QColor(pal.accent))
        gradient.setColorAt(1.0, QColor(pal.info if pal.name == "light" else "#312E81"))
        painter.fillPath(path, gradient)

        painter.save()
        painter.setClipPath(path)
        # Soft decorative rings + blobs
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 20))
        painter.drawEllipse(QPointF(self.width() - 26.0, 76.0), 104.0, 104.0)
        painter.setBrush(QColor(255, 255, 255, 12))
        painter.drawEllipse(QPointF(36.0, self.height() - 30.0), 128.0, 128.0)
        ring = QPen(QColor(255, 255, 255, 46), 1.4)
        painter.setPen(ring)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(self.width() - 6.0, 190.0), 58.0, 58.0)
        painter.drawEllipse(QPointF(self.width() - 6.0, 190.0), 86.0, 86.0)
        # Watermark glyph
        paint_glyph(painter, "spark", QRectF(self.width() - 138.0, self.height() - 250.0, 210.0, 210.0),
                    QColor(255, 255, 255, 26), stroke=1.0)
        painter.restore()

        # Brand mark tile
        tile = QRectF(32.0, 42.0, 38.0, 38.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 40))
        painter.drawRoundedRect(tile, 10.0, 10.0)
        logo_font = painter.font()
        logo_font.setPixelSize(13)
        logo_font.setBold(True)
        painter.setFont(logo_font)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(tile, Qt.AlignmentFlag.AlignCenter, "</>")

        name_font = painter.font()
        name_font.setPixelSize(21)
        name_font.setBold(True)
        painter.setFont(name_font)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(QRectF(30.0, 96.0, self.width() - 56.0, 34.0),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         "PTA AI Resolver")
        tag_font = painter.font()
        tag_font.setPixelSize(12)
        tag_font.setBold(False)
        painter.setFont(tag_font)
        painter.setPen(QColor(255, 255, 255, 190))
        painter.drawText(
            QRectF(30.0, 134.0, self.width() - 52.0, 52.0),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop) | int(Qt.TextFlag.TextWordWrap),
            "云端模型解题 · PTA 在线调试\n批量并发 · 实时同步进度",
        )

        # Bottom meta
        foot_font = painter.font()
        foot_font.setPixelSize(11)
        painter.setFont(foot_font)
        painter.setPen(QColor(255, 255, 255, 165))
        tag = f"v{self._version}" if self._version else ""
        painter.drawText(QRectF(30.0, self.height() - 52.0, self.width() - 56.0, 22.0),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         f"{tag}  ·  仅供个人学习使用".strip(" ·"))
        painter.end()


class _StepDots(QWidget):
    def __init__(self, count: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._count = max(1, count)
        self._index = 0
        self.setFixedHeight(12)
        self.setMinimumWidth(self._count * 16)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_index(self, index: int) -> None:
        self._index = max(0, min(self._count - 1, index))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        pal = palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        x = 0.0
        cy = self.height() / 2.0
        for i in range(self._count):
            if i == self._index:
                width = 20.0
                painter.setBrush(QColor(pal.accent))
                painter.drawRoundedRect(QRectF(x, cy - 3.0, width, 6.0), 3.0, 3.0)
                x += width + 6.0
            else:
                painter.setBrush(QColor(pal.border_strong))
                painter.drawEllipse(QPointF(x + 3.0, cy), 3.0, 3.0)
                x += 12.0
        painter.end()


class _StepPage(QWidget):
    def __init__(self, step: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        pal = palette()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.eyebrow = QLabel(step["eyebrow"], self)
        style_label(self.eyebrow, color=pal.accent, size=11, weight=700)
        layout.addWidget(self.eyebrow)
        layout.addSpacing(10)

        self.title = QLabel(step["title"], self)
        self.title.setWordWrap(True)
        style_label(self.title, color=pal.text, size=23, weight=700, wrap=True)
        layout.addWidget(self.title)
        layout.addSpacing(10)

        self.subtitle = QLabel(step["subtitle"], self)
        self.subtitle.setWordWrap(True)
        self.subtitle.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        style_label(self.subtitle, color=pal.text_secondary, size=13, wrap=True)
        layout.addWidget(self.subtitle)
        layout.addSpacing(22)

        for bullet_icon, bullet_title, bullet_desc in step["bullets"]:
            row = QWidget(self)
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(12)
            badge = IconBadge(bullet_icon, "accent", 34, radius=10, parent=row)
            texts = QVBoxLayout()
            texts.setContentsMargins(0, 0, 0, 0)
            texts.setSpacing(2)
            head = QLabel(bullet_title, row)
            style_label(head, color=pal.text, size=13, weight=600)
            desc = QLabel(bullet_desc, row)
            desc.setWordWrap(True)
            style_label(desc, color=pal.text_secondary, size=12, wrap=True)
            texts.addWidget(head)
            texts.addWidget(desc)
            row_layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
            row_layout.addLayout(texts, 1)
            layout.addWidget(row)
            layout.addSpacing(14)
        layout.addStretch(1)


class _Panel(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("obPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        pal = palette()
        self.setStyleSheet(
            f"QFrame#obPanel {{ background: {pal.surface}; border: 1px solid {pal.border}; "
            "border-radius: 18px; }"
        )


class OnboardingDialog(QDialog):
    """Modal overlay that walks the user through login, model setup and solving."""

    completed = pyqtSignal()

    def __init__(self, parent: QWidget | None = None, version: str = "") -> None:
        super().__init__(parent)
        self._version = version
        self._steps = STEPS
        self._index = 0
        self._finished = False

        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setWindowTitle("新手引导")

        self.panel = _Panel(self)
        self._shadow = QGraphicsDropShadowEffect(self.panel)
        self._shadow.setBlurRadius(48)
        self._shadow.setOffset(0, 18)
        self._shadow.setColor(QColor(0, 0, 0, 120))
        self.panel.setGraphicsEffect(self._shadow)

        panel_layout = QHBoxLayout(self.panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.setSpacing(0)

        self.brand = _BrandPane(version, self.panel)
        panel_layout.addWidget(self.brand)

        right = QWidget(self.panel)
        right.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(34, 30, 30, 24)
        right_layout.setSpacing(0)

        self.stack = QStackedWidget(right)
        self.stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")
        for step in self._steps:
            page = _StepPage(step, self.stack)
            page.setStyleSheet("background: transparent;")
            self.stack.addWidget(page)
        right_layout.addWidget(self.stack, 1)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 10, 0, 0)
        footer.setSpacing(8)
        self.dots = _StepDots(len(self._steps), right)
        self.skip_button = FlatButton("跳过引导", "ghost", right)
        self.back_button = FlatButton("上一步", "secondary", right)
        self.next_button = FlatButton("下一步", "primary", right)
        self.skip_button.clicked.connect(self._finish)
        self.back_button.clicked.connect(self._back)
        self.next_button.clicked.connect(self._next)
        footer.addWidget(self.dots)
        footer.addSpacing(6)
        footer.addWidget(self.skip_button)
        footer.addStretch(1)
        footer.addWidget(self.back_button)
        footer.addWidget(self.next_button)
        right_layout.addLayout(footer)

        panel_layout.addWidget(right, 1)

        self._go(0)

    # ------------------------------------------------------------- geometry
    def _overlay_parent(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        top_left = parent.mapToGlobal(QPoint(0, 0))
        self.move(top_left)
        self.resize(parent.width(), parent.height())

    def _layout_panel(self) -> None:
        width = min(880, max(720, self.width() - 160))
        height = min(566, max(520, self.height() - 140))
        x = (self.width() - width) // 2
        y = (self.height() - height) // 2
        self.panel.setGeometry(x, y, width, height)

    def showEvent(self, event) -> None:  # noqa: N802
        self._overlay_parent()
        super().showEvent(event)
        self._layout_panel()
        self.raise_()
        self.activateWindow()
        self.next_button.setFocus(Qt.FocusReason.OtherFocusReason)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._layout_panel()

    def paintEvent(self, _event) -> None:  # noqa: N802
        pal = palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(8, 12, 22, 150 if pal.name == "dark" else 104))
        painter.end()

    # ------------------------------------------------------------ navigation
    def _go(self, index: int) -> None:
        index = max(0, min(len(self._steps) - 1, index))
        self._index = index
        self.stack.setCurrentIndex(index)
        self.dots.set_index(index)
        self.back_button.setVisible(index > 0)
        last = index == len(self._steps) - 1
        self.next_button.setText("开始使用" if last else "下一步")
        self.skip_button.setVisible(not last)

    def _next(self) -> None:
        if self._index >= len(self._steps) - 1:
            self._finish()
        else:
            self._go(self._index + 1)

    def _back(self) -> None:
        self._go(self._index - 1)

    def _finish(self) -> None:
        if self._finished:
            return
        self._finished = True
        self.completed.emit()
        super().accept()

    def reject(self) -> None:  # Esc / Alt+F4 behaves like "跳过引导"
        if not self._finished:
            self._finished = True
            self.completed.emit()
        super().reject()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if key in (Qt.Key.Key_Escape,):
            self._finish()
            return
        if key in (Qt.Key.Key_Right, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._next()
            return
        if key == Qt.Key.Key_Left:
            self._back()
            return
        super().keyPressEvent(event)


__all__ = ["OnboardingDialog", "STEPS"]

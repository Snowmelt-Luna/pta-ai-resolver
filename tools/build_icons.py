"""Render docs/assets/logo.svg into application PNG and multi-size Windows ICO."""

from __future__ import annotations

import tempfile
from pathlib import Path

from PIL import Image
from PyQt6.QtCore import QSize
from PyQt6.QtGui import QGuiApplication, QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
SVG = ROOT / "docs" / "assets" / "logo.svg"
RESOURCES = ROOT / "app" / "resources"


def main() -> None:
    _app = QGuiApplication([])
    renderer = QSvgRenderer(str(SVG))
    if not renderer.isValid():
        raise RuntimeError(f"无法加载 SVG: {SVG}")

    size = 1024
    image = QImage(QSize(size, size), QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()

    with tempfile.TemporaryDirectory() as tmp:
        tmp_png = Path(tmp) / "base.png"
        if not image.save(str(tmp_png), "PNG"):
            raise RuntimeError("PNG 渲染失败")
        base = Image.open(tmp_png).convert("RGBA")

    RESOURCES.mkdir(parents=True, exist_ok=True)
    base.resize((512, 512), Image.Resampling.LANCZOS).save(RESOURCES / "app.png")
    base.save(
        RESOURCES / "app.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("icons generated:", RESOURCES / "app.png", RESOURCES / "app.ico")


if __name__ == "__main__":
    main()

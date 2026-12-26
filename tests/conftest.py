"""pytest configuration: QtWebEngine requires shared OpenGL contexts before QApplication."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)

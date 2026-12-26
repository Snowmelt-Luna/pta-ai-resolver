"""Version management tests: one source of truth, no hard-coded UI versions."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import app
from app.ui.widgets import onboarding

ROOT = Path(__file__).resolve().parents[1]
_UI_DIR = ROOT / "app" / "ui"
_HARDCODED_VERSION = re.compile(r"""["']v?\d+\.\d+\.\d+["']""")


def test_version_format() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", app.__version__), app.__version__


def test_pyproject_reads_dynamic_version_from_app() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = data["project"]
    assert "version" not in project, "pyproject 不应再写死版本号"
    assert project["dynamic"] == ["version"]
    assert data["tool"]["setuptools"]["dynamic"]["version"]["attr"] == "app.__version__"


def test_ui_has_no_hardcoded_version_literals() -> None:
    offenders: list[str] = []
    for path in sorted(_UI_DIR.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for match in _HARDCODED_VERSION.finditer(text):
            offenders.append(f"{path.relative_to(ROOT)}: {match.group(0)}")
    assert not offenders, "UI 中出现硬编码版本号: " + "; ".join(offenders)


def test_onboarding_receives_version_from_main_window() -> None:
    main_window = (ROOT / "app" / "ui" / "main_window.py").read_text(encoding="utf-8")
    assert "OnboardingDialog(self, version=__version__)" in main_window
    assert 'QLabel(f"v{__version__}"' in main_window
    source = Path(onboarding.__file__).read_text(encoding="utf-8")
    assert "__version__" not in source  # 引导页只接收参数，不自行读取版本

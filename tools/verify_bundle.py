"""Static verification of a one-folder PyInstaller build on Windows.

Usage: python tools/verify_bundle.py dist/PTA-AI-Resolver
Exits non-zero when a required Qt WebEngine or application resource is missing.
Supports PyInstaller 6.10+ ``_internal`` layout as well as flat one-folder builds.
"""

from __future__ import annotations

import sys
from pathlib import Path

REQUIRED_QT = (
    "bin/Qt6WebEngineCore.dll",
    "bin/Qt6WebEngineWidgets.dll",
    "bin/QtWebEngineProcess.exe",
    "plugins/platforms/qwindows.dll",
    "resources/qtwebengine_resources.pak",
    "resources/icudtl.dat",
    "resources/v8_context_snapshot.bin",
)
REQUIRED_APP = (
    "PTA-AI-Resolver.exe",
    "app/resources/app.png",
    "app/resources/fonts/HarmonyOS_Sans_SC_Regular.ttf",
    "app/resources/fonts/HarmonyOS_Sans_SC_Medium.ttf",
    "app/resources/fonts/HarmonyOS_Sans_SC_Bold.ttf",
)


def verify(root: Path) -> list[str]:
    missing: list[str] = []
    internal = root / "_internal"
    resource_root = internal if internal.is_dir() else root
    for rel in REQUIRED_APP:
        candidate = root / rel if rel == "PTA-AI-Resolver.exe" else resource_root / rel
        if not candidate.is_file():
            missing.append(rel)
    roots = [resource_root / "PyQt6" / "Qt6", resource_root / "Qt6", resource_root]
    qt = next((candidate for candidate in roots if (candidate / "bin").is_dir()), roots[0])
    for rel in REQUIRED_QT:
        if not (qt / rel).is_file():
            missing.append(f"{qt.relative_to(root)}/{rel}")
    return missing


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: python tools/verify_bundle.py <dist-dir>")
        return 2
    root = Path(sys.argv[1])
    missing = verify(root)
    if missing:
        print("Bundle verification FAILED, missing files:")
        for item in missing:
            print(f"  - {item}")
        return 1
    print(f"Bundle verification OK: {root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

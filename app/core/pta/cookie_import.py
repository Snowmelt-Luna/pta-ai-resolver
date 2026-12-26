"""Read QtWebEngine's persistent Cookie SQLite as a reliable cookie source."""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

from app.infra.logger import logger


def read_webengine_cookies(profile_dir: Path) -> list[dict[str, str]]:
    """Copy Chromium's Cookies DB to a temp file and return PTA cookie records."""
    source = Path(profile_dir) / "Cookies"
    if not source.is_file():
        return []
    tmp = Path(tempfile.gettempdir()) / f"pta_cookies_{os.getpid()}.db"
    rows: list[tuple] = []
    try:
        shutil.copy2(source, tmp)
        conn = sqlite3.connect(tmp)
        try:
            rows = conn.execute(
                "SELECT host_key, name, value, path FROM cookies WHERE host_key LIKE '%pintia.cn%'"
            ).fetchall()
        finally:
            conn.close()
    except (OSError, sqlite3.Error) as exc:
        logger.warning("读取 WebEngine Cookie 失败: %s", exc)
        return []
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass

    records: list[dict[str, str]] = []
    for host, name, value, path in rows:
        if name and value:
            records.append({
                "name": str(name),
                "value": str(value),
                "domain": str(host or "").lstrip("."),
                "path": str(path or "/"),
            })
    return records

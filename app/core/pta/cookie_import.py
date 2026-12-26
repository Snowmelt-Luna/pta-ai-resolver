"""Read PTA session cookies from QtWebEngine's persistent cookie database.

``cookieAdded`` can miss HttpOnly cookies written before the signal was attached,
so the login flow falls back to Chromium's own SQLite cookie store.  On Windows
the protected values carry a ``v10`` prefix and are DPAPI encrypted.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

from app.infra.logger import logger

_CANDIDATES = ("Cookies", "Network/Cookies", "Default/Cookies")


def _decrypt(blob: bytes) -> str:
    if not blob:
        return ""
    try:
        if blob[:3] in (b"v10", b"v11"):
            import win32crypt  # type: ignore[import-not-found]

            _, data = win32crypt.CryptUnprotectData(blob[3:])
            return data.decode("utf-8", errors="ignore")
        return blob.decode("utf-8", errors="ignore")
    except Exception as exc:  # noqa: BLE001 - a single bad row must not abort
        logger.debug("Cookie 解密失败: %s", exc)
        return ""


def read_webengine_cookies(profile_dir: Path) -> list[dict[str, str]]:
    """Return ``[{name, domain, path, value}]`` for ``pintia.cn`` cookies."""
    db_file: Path | None = None
    for rel in _CANDIDATES:
        candidate = profile_dir / rel
        if candidate.is_file():
            db_file = candidate
            break
    if db_file is None:
        return []

    fd, raw_name = tempfile.mkstemp(prefix="pta_cookie_snapshot_", suffix=".db")
    os.close(fd)
    snapshot = Path(raw_name)
    try:
        # Copy WAL/SHM alongside the main DB so uncheckpointed cookies are visible.
        for suffix in ("", "-wal", "-shm"):
            src = Path(str(db_file) + suffix)
            if src.is_file():
                shutil.copy2(src, str(snapshot) + suffix)
        conn = sqlite3.connect(snapshot, timeout=5.0)
        try:
            rows = conn.execute(
                "SELECT host_key, name, value, encrypted_value, path FROM cookies "
                "WHERE host_key LIKE '%pintia.cn%'"
            ).fetchall()
        finally:
            conn.close()
    except (OSError, sqlite3.Error) as exc:
        logger.warning("读取 WebEngine Cookie 库失败: %s", exc)
        return []
    finally:
        for suffix in ("", "-wal", "-shm"):
            Path(str(snapshot) + suffix).unlink(missing_ok=True)

    records: list[dict[str, str]] = []
    for host_key, name, value, encrypted, path in rows:
        text = str(value or "") or _decrypt(bytes(encrypted or b""))
        if not name or not text:
            continue
        records.append({
            "name": str(name),
            "domain": str(host_key or "").lstrip("."),
            "path": str(path or "/"),
            "value": text,
        })
    return records

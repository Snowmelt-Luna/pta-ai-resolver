"""Local disk cache for PTA statement images (keeps offline browsing fast)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import httpx

from app.infra.config import data_dir
from app.infra.logger import logger

IMAGE_BASE = "https://images.ptausercontent.com"


def resolve_url(ref: str) -> str:
    """Normalise a statement image reference to an absolute URL."""
    ref = ref.strip()
    if ref.startswith(("http://", "https://")):
        return ref
    if ref.startswith("~/"):
        ref = ref[2:]
    return f"{IMAGE_BASE}/{ref.lstrip('/')}"


def cache_dir() -> Path:
    path = data_dir() / "images"
    path.mkdir(parents=True, exist_ok=True)
    return path


def local_path(url: str) -> Path:
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:24]
    return cache_dir() / digest


def is_cached(url: str) -> Path | None:
    """Return the cached path without performing any network I/O."""
    target = local_path(url)
    return target if target.is_file() and target.stat().st_size > 0 else None


def ensure_cached(url: str, timeout: float = 5.0) -> Path | None:
    """Return a local file for the image, downloading it on first use."""
    target = local_path(url)
    if target.is_file() and target.stat().st_size > 0:
        return target
    try:
        with httpx.Client(trust_env=False, timeout=timeout, follow_redirects=True) as client:
            resp = client.get(url)
        if resp.status_code != 200 or not resp.content:
            return None
        target.write_bytes(resp.content)
        return target
    except (httpx.HTTPError, OSError) as exc:
        logger.debug("题面图片下载失败 %s: %s", url, exc)
        return None

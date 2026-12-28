"""GitHub Releases update checker (lightweight, opt-in friendly).

The desktop app only *checks* for a newer stable release and points the user
at the official release page.  It never downloads or executes an update by
itself; distribution remains under the existing GitHub Actions workflow.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

GITHUB_REPO = "Snowmelt-Luna/pta-ai-resolver"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"
RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"

_VERSION_RE = re.compile(
    r"^[vV]?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$"
)


class UpdateCheckError(RuntimeError):
    """Raised when the release feed cannot be fetched or parsed."""


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    tag_name: str
    title: str
    notes: str
    html_url: str
    published_at: str
    download_url: str = ""
    download_name: str = ""
    download_size: int = 0
    has_update: bool = False


def version_key(value: str) -> tuple[int, int, int, int, tuple[tuple[int, int | str], ...]]:
    """Return a SemVer-like sortable key; build metadata is ignored."""
    match = _VERSION_RE.match((value or "").strip())
    if not match:
        raise ValueError(f"无法识别的版本号：{value!r}")
    major, minor, patch = (int(match.group(i)) for i in (1, 2, 3))
    prerelease = match.group(4)
    if prerelease is None:
        return major, minor, patch, 1, ()
    identifiers = []
    for part in prerelease.split("."):
        if not part:
            raise ValueError(f"无法识别的版本号：{value!r}")
        # Numeric identifiers sort before alphanumeric ones per SemVer.
        identifiers.append((0, int(part)) if part.isdigit() else (1, part.lower()))
    return major, minor, patch, 0, tuple(identifiers)


def is_newer_version(latest: str, current: str) -> bool:
    """True when ``latest`` is strictly newer than ``current`` (ignoring +build)."""
    try:
        return version_key(latest) > version_key(current)
    except ValueError:
        return False


def _safe_https_url(value: Any, fallback: str) -> str:
    text = str(value or "").strip()
    parsed = urlparse(text)
    if parsed.scheme == "https" and parsed.netloc:
        return text
    return fallback


def parse_latest_release(payload: Any, current_version: str) -> ReleaseInfo:
    """Parse a GitHub ``releases/latest`` payload into a UI-friendly object."""
    if not isinstance(payload, dict):
        raise UpdateCheckError("更新服务返回了无法识别的数据")
    tag = str(payload.get("tag_name") or "").strip()
    if not tag:
        raise UpdateCheckError("更新服务未提供版本号")
    try:
        version_key(tag)
    except ValueError as exc:
        raise UpdateCheckError(f"更新服务的版本号格式异常：{tag}") from exc

    assets = payload.get("assets") if isinstance(payload.get("assets"), list) else []
    chosen: dict[str, Any] | None = None
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        if not name.lower().endswith(".zip"):
            continue
        url = str(asset.get("browser_download_url") or "")
        if urlparse(url).scheme != "https":
            continue
        if chosen is None or "PTA-AI-Resolver" in name:
            chosen = asset
            if "PTA-AI-Resolver" in name:
                break

    notes = str(payload.get("body") or "").strip()
    if len(notes) > 6000:
        notes = notes[:6000].rstrip() + "\n…"
    download_url = _safe_https_url(chosen.get("browser_download_url") if chosen else "", "")
    size = 0
    if chosen is not None:
        try:
            size = max(0, int(chosen.get("size") or 0))
        except (TypeError, ValueError):
            size = 0
    return ReleaseInfo(
        version=tag.lstrip("vV"),
        tag_name=tag,
        title=str(payload.get("name") or tag).strip() or tag,
        notes=notes,
        html_url=_safe_https_url(payload.get("html_url"), RELEASES_PAGE_URL),
        published_at=str(payload.get("published_at") or ""),
        download_url=download_url,
        download_name=str(chosen.get("name") or "") if chosen else "",
        download_size=size,
        has_update=is_newer_version(tag, current_version),
    )


def fetch_latest_release(
    current_version: str,
    client: httpx.Client | None = None,
) -> ReleaseInfo:
    """Query GitHub's latest release; raise ``UpdateCheckError`` on any failure."""
    owns_client = client is None
    http = client or httpx.Client(
        timeout=8.0,
        follow_redirects=True,
        trust_env=True,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"PTA-AI-Resolver/{current_version}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        response = http.get(RELEASES_API_URL)
    except httpx.HTTPError as exc:
        raise UpdateCheckError(f"无法连接更新服务：{exc}") from exc
    finally:
        if owns_client:
            http.close()
    if response.status_code == 404:
        raise UpdateCheckError("尚未找到公开的 Release")
    if response.status_code == 403:
        raise UpdateCheckError("GitHub API 暂时限流，请稍后再试")
    if response.status_code >= 400:
        raise UpdateCheckError(f"更新服务返回 HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise UpdateCheckError("更新服务返回了非 JSON 数据") from exc
    return parse_latest_release(payload, current_version)

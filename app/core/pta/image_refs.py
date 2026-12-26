"""Extract and resolve PTA problem-statement images (~/xxx.jpg -> images.ptausercontent.com)."""

from __future__ import annotations

import base64
import re
from functools import lru_cache

import httpx

IMAGE_BASE = "https://images.ptausercontent.com"
_TILDE_RE = re.compile(r"~/([\w.\-/]+\.(?:jpg|jpeg|png|gif|webp|bmp))", re.IGNORECASE)


def extract_image_urls(content: str) -> list[str]:
    """Return absolute URLs for every PTA image reference in the statement."""
    seen: set[str] = set()
    urls: list[str] = []
    for match in _TILDE_RE.finditer(content or ""):
        path = match.group(1).lstrip("/")
        url = f"{IMAGE_BASE}/{path}"
        if url not in seen:
            seen.add(url)
            urls.append(url)
    return urls


@lru_cache(maxsize=128)
def fetch_image_data_url(url: str, timeout: float = 10.0) -> str | None:
    """Download a PTA image and encode it as an OpenAI-compatible data URL."""
    try:
        with httpx.Client(trust_env=False, timeout=timeout, follow_redirects=True) as client:
            resp = client.get(url)
        if resp.status_code != 200:
            return None
        mime = (resp.headers.get("content-type") or "image/jpeg").split(";")[0].strip()
        if not mime.startswith("image/"):
            return None
        encoded = base64.b64encode(resp.content).decode("ascii")
        return f"data:{mime};base64,{encoded}"
    except httpx.HTTPError:
        return None

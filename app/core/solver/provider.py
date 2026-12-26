"""OpenAI-compatible cloud LLM provider."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.core.pta.image_refs import fetch_image_data_url
from app.infra.config import Settings
from app.infra.logger import logger
from app.infra.secure_store import SecretStore

API_KEY_SECRET = "api_key"

_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


class ProviderError(Exception):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def extract_json(text: str) -> dict[str, Any]:
    """Parse the first JSON object from raw model output."""
    cleaned = (text or "").strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except ValueError:
        pass

    match = _FENCE_RE.search(cleaned)
    if match:
        try:
            parsed = json.loads(match.group(1))
        except ValueError as exc:
            raise ProviderError("模型输出中的 JSON 代码块无法解析") from exc
        if isinstance(parsed, dict):
            return parsed

    start = cleaned.find("{")
    if start >= 0:
        depth = 0
        in_string = False
        escape = False
        for index in range(start, len(cleaned)):
            char = cleaned[index]
            if in_string:
                if escape:
                    escape = False
                elif char == "\\":
                    escape = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    try:
                        parsed = json.loads(cleaned[start:index + 1])
                    except ValueError as exc:
                        raise ProviderError("模型输出中的 JSON 对象无法解析") from exc
                    if isinstance(parsed, dict):
                        return parsed
                    break
    raise ProviderError("模型输出中未找到合法 JSON 对象")


class CloudProvider:
    """Thin httpx client for /v1/chat/completions."""

    def __init__(self, settings: Settings, secrets: SecretStore | None = None) -> None:
        self.settings = settings
        self.secrets = secrets or SecretStore()
        self.api_key = self.secrets.get(API_KEY_SECRET)
        # trust_env=True: follows system proxy for overseas LLM endpoints when configured
        self.client = httpx.Client(
            base_url=settings.api.base_url.rstrip("/") + "/",
            timeout=settings.api.timeout_sec,
            trust_env=True,
        )

    def close(self) -> None:
        self.client.close()

    def chat(self, system: str, user: str, image_urls: list[str] | None = None) -> str:
        if not self.api_key:
            raise ProviderError("未配置 API Key，请在设置页填写并保存")
        if not self.settings.api.base_url:
            raise ProviderError("未配置 Base URL")

        user_content: object = user
        if image_urls:
            parts: list[dict[str, object]] = [{"type": "text", "text": user}]
            for url in image_urls[:6]:
                data_url = fetch_image_data_url(url)
                if data_url:
                    parts.append({"type": "image_url", "image_url": {"url": data_url}})
            if len(parts) > 1:
                user_content = parts
            else:
                logger.warning("题面图片下载失败，降级为纯文本请求")

        payload = {
            "model": self.settings.api.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_content},
            ],
            "stream": False,
        }
        url = "chat/completions"
        try:
            resp = self.client.post(url, json=payload, headers={"Authorization": f"Bearer {self.api_key}"})
        except httpx.HTTPError as exc:
            raise ProviderError(f"模型请求失败: {exc}") from exc

        if resp.status_code >= 400:
            logger.warning("模型接口错误 status=%s body=%s", resp.status_code, resp.text[:300])
            if image_urls and resp.status_code == 400 and any(
                word in resp.text.lower() for word in ("image", "vision", "multimodal")
            ):
                raise ProviderError("当前模型不支持图片输入，请在设置页更换支持视觉的模型")
            raise ProviderError(f"模型接口返回 {resp.status_code}: {resp.text[:200]}", resp.status_code)

        try:
            data = resp.json()
            return str(data["choices"][0]["message"]["content"] or "")
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"模型响应格式异常: {exc}") from exc

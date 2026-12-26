"""Tests for PTA statement image resolution and multimodal request shape."""

from __future__ import annotations

import json

from app.core.pta.image_refs import IMAGE_BASE, extract_image_urls
from app.core.solver.provider import CloudProvider
from app.infra.config import Settings


class _StubSecrets:
    def get(self, key, default=""):
        return "sk-test-key" if key == "api_key" else default

    def set(self, key, value):
        pass

    def delete(self, key):
        pass


def test_extract_image_urls() -> None:
    content = "规则如图所示 ~/a7267093-4515-4212-b862-61b783732389.jpg\n再次引用 ~/a7267093-4515-4212-b862-61b783732389.jpg 和 ~/b.png"
    urls = extract_image_urls(content)
    assert urls == [
        f"{IMAGE_BASE}/a7267093-4515-4212-b862-61b783732389.jpg",
        f"{IMAGE_BASE}/b.png",
    ]
    assert extract_image_urls("纯文本题面") == []


def test_multimodal_chat_payload(monkeypatch) -> None:
    import app.core.solver.provider as provider_module

    monkeypatch.setattr(
        provider_module, "fetch_image_data_url",
        lambda url: "data:image/jpeg;base64,AAAA",
    )
    captured: list[dict] = []

    provider = CloudProvider(Settings(), secrets=_StubSecrets())  # type: ignore[arg-type]
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]}, request=request)

    provider.client.close()
    provider.client = httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url="https://api.deepseek.com/v1/",
    )
    result = provider.chat("system", "题面", [f"{IMAGE_BASE}/a.jpg"])
    provider.close()

    assert result == '{"ok": true}'
    content = captured[0]["messages"][1]["content"]
    assert isinstance(content, list)
    assert content[0] == {"type": "text", "text": "题面"}
    assert content[1]["image_url"]["url"] == "data:image/jpeg;base64,AAAA"

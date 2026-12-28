"""Application settings and verified OpenAI-compatible provider presets."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

APP_DIR_NAME = "PTA AI Resolver"


def data_dir() -> Path:
    override = os.environ.get("PTA_RESOLVER_DATA_DIR")
    base = override or os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / "AppData" / "Local"
    path = root / APP_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


# Endpoints verified against official docs (2026-12):
# DeepSeek  https://api-docs.deepseek.com
# Qwen      https://help.aliyun.cn/zh/model-studio/compatibility-of-openai-with-dashscope
# Kimi      https://platform.moonshot.cn/docs/api/
API_PRESETS: dict[str, dict[str, str]] = {
    "DeepSeek": {
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
    },
    "通义千问": {
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
    },
    "Kimi": {
        "base_url": "https://api.moonshot.cn/v1",
        "model": "kimi-k2.7-code-highspeed",
    },
    "OpenAI": {
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
    },
    "自定义": {"base_url": "", "model": ""},
}


class ApiSettings(BaseModel):
    preset: str = "DeepSeek"
    base_url: str = API_PRESETS["DeepSeek"]["base_url"]
    model: str = API_PRESETS["DeepSeek"]["model"]
    timeout_sec: float = Field(default=60.0, gt=0, le=600)

    @field_validator("base_url")
    @classmethod
    def _check_base_url(cls, value: str) -> str:
        text = (value or "").strip()
        if text and not text.startswith(("https://", "http://")):
            raise ValueError("Base URL 必须以 https:// 或 http:// 开头")
        return text


class PtaSettings(BaseModel):
    base_url: str = "https://pintia.cn"
    passport_url: str = "https://pintia.cn/auth/login"
    passport_api_url: str = "https://passport.pintia.cn"
    submit_interval_sec: float = Field(default=1.5, ge=0.2, le=30.0)
    max_retries_on_throttle: int = Field(default=2, ge=0, le=10)


class SolverSettings(BaseModel):
    ai_concurrency: int = Field(default=3, ge=1, le=8)
    max_fix_rounds: int = Field(default=3, ge=1, le=10)
    # PTA online debug polling (replaces the old local sandbox)
    debug_timeout_sec: float = Field(default=25.0, ge=5.0, le=120.0)
    debug_poll_interval: float = Field(default=1.0, ge=0.2, le=5.0)
    default_compiler: str = "PYTHON3"


class AutomationSettings(BaseModel):
    # semi = manual confirmation before exam hand-in; auto = allow auto hand-in for practice sets
    mode: Literal["semi", "auto"] = "semi"
    auto_submit_practice: bool = False
    exam_confirm_required: bool = True
    # Opt-in external side effects: both default to False so nothing changes online silently.
    auto_write_objective: bool = False
    auto_submit_programming: bool = False
    custom_samples: bool = True


class UpdateSettings(BaseModel):
    """Opt-out-able daily check against the public GitHub Releases feed."""

    auto_check: bool = True
    last_checked_at: str = ""
    skipped_version: str = ""


class Settings(BaseModel):
    theme: Literal["AUTO", "LIGHT", "DARK"] = "AUTO"
    onboarding_done: bool = False
    api: ApiSettings = Field(default_factory=ApiSettings)
    pta: PtaSettings = Field(default_factory=PtaSettings)
    solver: SolverSettings = Field(default_factory=SolverSettings)
    automation: AutomationSettings = Field(default_factory=AutomationSettings)
    updates: UpdateSettings = Field(default_factory=UpdateSettings)

    @field_validator("theme", mode="before")
    @classmethod
    def _upper_theme(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    def apply_preset(self, name: str) -> None:
        preset = API_PRESETS.get(name)
        if not preset:
            raise ValueError(f"未知预设: {name}")
        self.api.preset = name
        self.api.base_url = preset["base_url"]
        self.api.model = preset["model"]


def config_path() -> Path:
    return data_dir() / "config.json"


def load_settings() -> Settings:
    path = config_path()
    if not path.exists():
        return Settings()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return Settings.model_validate(raw)
    except (OSError, ValueError):
        return Settings()


def save_settings(settings: Settings) -> Path:
    path = config_path()
    # Replace atomically so a crash mid-write can never truncate the user's config.
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(settings.model_dump_json(indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return path

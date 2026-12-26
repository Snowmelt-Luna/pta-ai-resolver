"""Session keeper: domain-aware DPAPI cookie persistence and dual liveness check."""

from __future__ import annotations

import json
from typing import Any

import httpx
from PyQt6.QtCore import QObject, pyqtSignal

from app.infra.config import Settings
from app.infra.logger import logger
from app.infra.secure_store import SecretStore

COOKIES_SECRET_KEY = "pta_cookies"
COOKIE_RECORDS_SECRET_KEY = "pta_cookie_records"

# PTA error codes that indicate an unauthenticated session
NOT_LOGGED_IN_CODES = {"USER_NOT_FOUND", "NOT_LOGGED_IN", "UNAUTHORIZED", "TOKEN_EXPIRED"}


class SessionKeeper(QObject):
    logged_in_changed = pyqtSignal(bool)

    def __init__(self, settings: Settings, secrets: SecretStore | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.secrets = secrets or SecretStore()
        self.cookies: dict[str, str] = {}
        self.cookie_records: list[dict[str, str]] = []
        self.client: httpx.Client = self._build_client()

    def _build_client(self) -> httpx.Client:
        jar = httpx.Cookies()
        for rec in self.cookie_records:
            domain = rec.get("domain", "").lstrip(".") or None
            path = rec.get("path") or "/"
            jar.set(rec["name"], rec["value"], domain=domain, path=path)
        # trust_env=False: PTA is a domestic site, always bypass system proxies
        return httpx.Client(
            base_url=self.settings.pta.base_url,
            cookies=jar,
            trust_env=False,
            timeout=15.0,
            headers={
                "Accept": "application/json;charset=UTF-8",
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Origin": "https://pintia.cn",
                "Referer": "https://pintia.cn/",
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
            },
        )

    @staticmethod
    def _dedupe(records: list[dict[str, str]]) -> list[dict[str, str]]:
        seen: dict[tuple[str, str, str], str] = {}
        for rec in records:
            name = str(rec.get("name") or "").strip()
            value = str(rec.get("value") or "")
            if not name or not value:
                continue
            key = (name, str(rec.get("domain") or "").lstrip("."), str(rec.get("path") or "/"))
            seen[key] = value
        return [
            {"name": k[0], "domain": k[1], "path": k[2], "value": v}
            for k, v in seen.items()
        ]

    def set_cookie_records(self, records: list[dict[str, str]], persist: bool = True) -> None:
        self.cookie_records = self._dedupe(records)
        self.cookies = {r["name"]: r["value"] for r in self.cookie_records}
        self.client.close()
        self.client = self._build_client()
        if persist:
            self.secrets.set(COOKIE_RECORDS_SECRET_KEY, json.dumps(self.cookie_records, ensure_ascii=False))
            self.secrets.set(COOKIES_SECRET_KEY, json.dumps(self.cookies, ensure_ascii=False))
            logger.info("会话 Cookie 已更新（%d 项，含域信息）", len(self.cookie_records))
        else:
            logger.debug("工作会话 Cookie 已装载（%d 项）", len(self.cookie_records))

    def set_cookies(self, cookies: dict[str, str], persist: bool = True) -> None:
        records = [
            {"name": k, "value": v, "domain": "pintia.cn", "path": "/"}
            for k, v in cookies.items()
        ]
        self.set_cookie_records(records, persist=persist)

    def load_from_store(self) -> bool:
        raw = self.secrets.get(COOKIE_RECORDS_SECRET_KEY)
        if raw:
            try:
                records = json.loads(raw)
                if isinstance(records, list) and records:
                    self.set_cookie_records(records, persist=False)
                    return True
            except ValueError:
                logger.warning("已保存的 Cookie 记录损坏，尝试旧格式")
        raw = self.secrets.get(COOKIES_SECRET_KEY)
        if not raw:
            return False
        try:
            data = json.loads(raw)
            if isinstance(data, dict) and data:
                self.set_cookies({str(k): str(v) for k, v in data.items()}, persist=False)
                return True
        except ValueError:
            logger.warning("已保存的 Cookie 数据损坏，已忽略")
        return False

    def clear(self) -> None:
        self.secrets.delete(COOKIE_RECORDS_SECRET_KEY)
        self.secrets.delete(COOKIES_SECRET_KEY)
        self.set_cookies({}, persist=False)
        self.logged_in_changed.emit(False)
        logger.info("会话已清除")

    def check(self) -> bool:
        """Return True only when passport /api/u/current confirms an authenticated user."""
        if not self.cookies:
            return False
        try:
            resp = self.client.get(f"{self.settings.pta.passport_api_url.rstrip('/')}/api/u/current")
        except httpx.HTTPError as exc:
            logger.warning("会话判活请求失败: %s", exc)
            return False

        ok = resp.status_code == 200 and self._is_authenticated_payload(resp)
        if not ok:
            logger.info("会话判活失败 status=%s body=%s", resp.status_code, resp.text[:200])
        return ok

    def check_main_site(self) -> bool:
        """Verify main-site API accepts the cookie set (requires PTASession, not just JSESSIONID)."""
        try:
            resp = self.client.get(
                "/api/problem-sets",
                params={"filter": "{}", "limit": 1, "order_by": "END_AT", "asc": "true"},
            )
        except httpx.HTTPError as exc:
            logger.warning("主域接口探测失败: %s", exc)
            return False
        ok = resp.status_code == 200 and self._is_json_payload(resp)
        if not ok:
            logger.info("主域接口未通过 status=%s body=%s", resp.status_code, resp.text[:200])
        return ok

    def is_ready(self) -> bool:
        return self.check() and self.check_main_site()

    @staticmethod
    def _is_json_payload(resp: httpx.Response) -> bool:
        try:
            payload: Any = resp.json()
        except ValueError:
            return False
        if not isinstance(payload, dict):
            return False
        err = payload.get("error")
        err_code = str(err.get("code") or "") if isinstance(err, dict) else ""
        code = str(payload.get("code") or payload.get("errorCode") or "")
        return err_code not in NOT_LOGGED_IN_CODES and code not in NOT_LOGGED_IN_CODES

    @staticmethod
    def _is_authenticated_payload(resp: httpx.Response) -> bool:
        try:
            payload: Any = resp.json()
        except ValueError:
            return False
        if isinstance(payload, dict):
            err = payload.get("error")
            err_code = str(err.get("code") or "") if isinstance(err, dict) else ""
            if err_code in NOT_LOGGED_IN_CODES:
                return False
            code = str(payload.get("code") or payload.get("errorCode") or "")
            if code in NOT_LOGGED_IN_CODES:
                return False
            user = payload.get("user")
            if isinstance(user, dict) and bool(user):
                return True
            data = payload.get("data") or payload
            if isinstance(data, dict) and (data.get("id") or data.get("email") or data.get("username")):
                return True
            return bool(data) and code not in NOT_LOGGED_IN_CODES
        return False

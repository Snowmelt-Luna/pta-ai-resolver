"""Login flow: official page in embedded browser -> automatic cookie capture."""

from __future__ import annotations

import threading

from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtSignal
from PyQt6.QtNetwork import QNetworkCookie
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PyQt6.QtWebEngineWidgets import QWebEngineView

from app.core.pta.cookie_import import read_webengine_cookies
from app.core.pta.session import SessionKeeper
from app.infra.config import Settings, data_dir
from app.infra.logger import logger
from app.ui.widgets.login_dialog import LoginDialog


class LoginFlow(QObject):
    succeeded = pyqtSignal(dict)
    cancelled = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(
        self,
        settings: Settings,
        session: SessionKeeper,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.session = session
        self.profile: QWebEngineProfile | None = None
        self.dialog: LoginDialog | None = None
        self._view: QWebEngineView | None = None
        self._page: QWebEnginePage | None = None
        self._cookies: dict[tuple[str, str, str], str] = {}
        self._cookie_lock = threading.RLock()
        self._verify_timer = QTimer(self)
        self._verify_timer.setSingleShot(True)
        self._verify_timer.timeout.connect(self._verify_session)
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(1500)
        self._poll_timer.timeout.connect(self._poll_check)
        self._finished = False
        self._cookies_reloaded = False

    def start(self) -> None:
        """Open the standalone official login dialog."""
        self._finished = False
        self._cookies_reloaded = False
        self._cookies.clear()
        self._verify_timer.stop()
        self._poll_timer.start()

        storage = data_dir() / "web_profile"
        storage.mkdir(parents=True, exist_ok=True)

        # defaultProfile() is off-the-record; a named persistent profile is required.
        self.profile = QWebEngineProfile("pta-login", self)
        self.profile.setPersistentStoragePath(str(storage))
        self.profile.setCachePath(str(storage / "cache"))
        self.profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
        self.profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
        )
        cookie_store = self.profile.cookieStore()
        cookie_store.cookieAdded.connect(self._on_cookie_added)
        cookie_store.cookieRemoved.connect(self._on_cookie_removed)
        cookie_store.loadAllCookies()

        page = QWebEnginePage(self.profile, self)
        self._page = page
        view = QWebEngineView()
        view.setPage(page)
        self._view = view
        view.urlChanged.connect(self._on_url_changed)
        view.loadFinished.connect(self._on_load_finished)

        self.dialog = LoginDialog(view, parent=None)
        self.dialog.cancelled.connect(self._on_cancelled)
        self.dialog.show()
        view.load(QUrl(self.settings.pta.passport_url))
        logger.info("已打开 PTA 官方登录页")

    def _cookie_key(self, cookie: QNetworkCookie) -> tuple[str, str, str] | None:
        domain = cookie.domain().lstrip(".")
        if "pintia.cn" not in domain:
            return None
        name = bytes(cookie.name()).decode("utf-8", errors="ignore")
        return (name, domain, cookie.path() or "/") if name else None

    def _on_cookie_added(self, cookie: QNetworkCookie) -> None:
        # Runs on Chromium's IO thread: keep this handler strictly lightweight.
        key = self._cookie_key(cookie)
        if key is None:
            return
        value = bytes(cookie.value()).decode("utf-8", errors="ignore")
        with self._cookie_lock:
            self._cookies[key] = value

    def _on_cookie_removed(self, cookie: QNetworkCookie) -> None:
        key = self._cookie_key(cookie)
        if key is None:
            return
        with self._cookie_lock:
            self._cookies.pop(key, None)

    def _on_url_changed(self, url: QUrl) -> None:
        self._check_login_redirect(url)

    def _on_load_finished(self, _ok: bool) -> None:
        if self._view is not None:
            self._check_login_redirect(self._view.url())

    def _check_login_redirect(self, url: QUrl) -> None:
        if self._finished:
            return
        host = url.host()
        path = url.path()
        on_main_site = (
            (host == "pintia.cn" or host.endswith(".pintia.cn"))
            and not path.startswith("/auth/")
        )
        if on_main_site and not self._verify_timer.isActive():
            self._verify_timer.start(2000)

    def _poll_check(self) -> None:
        """Recover from cookie/URL race: re-check when already on the main site."""
        if self._finished or self._verify_timer.isActive() or self._view is None:
            return
        self._check_login_redirect(self._view.url())

    def _verify_session(self) -> None:
        if self._finished:
            return
        if not self._cookies_reloaded and self.profile is not None:
            self._cookies_reloaded = True
            # Force re-emission of every stored cookie (including HttpOnly PTASession)
            self.profile.cookieStore().loadAllCookies()
            self._verify_timer.start(700)
            return

        records = self._collect_records()
        if not records:
            return
        self.session.set_cookie_records(records, persist=False)
        if self.session.is_ready():
            self.session.set_cookie_records(records, persist=True)
            self._finished = True
            self.session.logged_in_changed.emit(True)
            logger.info("登录成功，Cookie 已持久化")
            self.succeeded.emit(dict(self.session.cookies))
            self.cleanup()
        else:
            logger.info("跳转后会话尚未完全生效，保持在登录页等待用户完成操作")

    def _collect_records(self) -> list[dict[str, str]]:
        with self._cookie_lock:
            records = [
                {"name": name, "domain": domain.lstrip("."), "path": path or "/", "value": value}
                for (name, domain, path), value in self._cookies.items()
            ]
        # Chromium's persistent Cookie DB is authoritative for HttpOnly cookies
        from_db = read_webengine_cookies(data_dir() / "web_profile")
        merged: dict[tuple[str, str, str], str] = {}
        for rec in records + from_db:
            merged[(rec["name"], rec["domain"].lstrip("."), rec["path"] or "/")] = rec["value"]
        return [
            {"name": k[0], "domain": k[1], "path": k[2], "value": v}
            for k, v in merged.items()
        ]

    def _on_cancelled(self) -> None:
        if not self._finished:
            self._finished = True
            self.cancelled.emit()
            logger.info("用户取消登录")
            self.cleanup()

    def cleanup(self) -> None:
        self._verify_timer.stop()
        self._poll_timer.stop()
        if self.dialog is not None:
            dialog = self.dialog
            self.dialog = None
            dialog.close_by_flow()
            dialog.deleteLater()
        view = self._view
        self._view = None
        page = self._page
        self._page = None
        if view is not None:
            view.stop()
            view.setPage(None)
            view.deleteLater()
        if page is not None:
            page.deleteLater()
        if self.profile is not None:
            profile = self.profile
            self.profile = None
            profile.cookieStore().cookieAdded.disconnect(self._on_cookie_added)
            profile.cookieStore().cookieRemoved.disconnect(self._on_cookie_removed)
            profile.deleteLater()

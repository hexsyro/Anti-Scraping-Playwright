import random
from typing import Sequence, Tuple

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - allows import without Playwright
    from typing import Any
    sync_playwright = Any

from ._compat import (
    normalize_browser_args,
    require_playwright,
    write_private_json,
)
from ._stealth_scripts import ALL_SCRIPTS, StealthScriptInstaller


class StealthContext:
    """Reusable Playwright stealth context."""

    USER_AGENTS = [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36",
        "Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/119.0.0.0 Safari/537.36",
    ]

    def __init__(
        self,
        headless: bool = False,
        proxy: dict | None = None,
        user_data_dir: str | None = None,
        storage_state: str | None = None,
        verify_ssl: bool = True,
        extra_browser_args: Sequence[str] = (),
    ):
        self.headless = headless
        self.proxy = proxy
        self.user_data_dir = user_data_dir
        self.storage_state = storage_state
        self.verify_ssl = verify_ssl
        # Opt-in only: flags such as --no-sandbox disable browser protections.
        self.extra_browser_args: Tuple[str, ...] = normalize_browser_args(
            extra_browser_args, "extra_browser_args"
        )

        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None
        self._script_installer = StealthScriptInstaller()

    def launch(self):
        if self.user_data_dir and self.storage_state:
            raise ValueError(
                "storage_state cannot be combined with user_data_dir; "
                "use a fresh context or apply the state after launch"
            )
        if self.playwright is not None:
            # A second launch must not leak the previous browser/driver.
            self.close()
        require_playwright()
        self.playwright = sync_playwright().start()

        launch_args = {
            "headless": self.headless,
            "args": [
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
                *self.extra_browser_args,
            ],
        }
        if self.proxy:
            launch_args["proxy"] = self.proxy

        context_args = {
            "user_agent": random.choice(self.USER_AGENTS),
            "viewport": {"width": 1366, "height": 768},
            "device_scale_factor": 1,
            "locale": "en-US",
            "timezone_id": "Asia/Colombo",
            "java_script_enabled": True,
            "ignore_https_errors": not self.verify_ssl,
        }
        if self.storage_state:
            context_args["storage_state"] = self.storage_state

        try:
            if self.user_data_dir:
                # A persistent profile is owned by the context, not by a
                # separately launched browser.
                persistent_options = {**launch_args, **context_args}
                self.context = self.playwright.chromium.launch_persistent_context(
                    self.user_data_dir, **persistent_options
                )
                self.browser = None
            else:
                self.browser = self.playwright.chromium.launch(**launch_args)
                self.context = self.browser.new_context(**context_args)

            self._apply_stealth_scripts()
            # Persistent profiles already contain an initial page; reusing it
            # avoids leaving a stray about:blank tab open for the whole session.
            pages = getattr(self.context, "pages", None)
            if isinstance(pages, (list, tuple)) and pages:
                self.page = pages[0]
            else:
                self.page = self.context.new_page()
            return self.page
        except Exception:
            # Never leak the Playwright driver if setup fails.
            self.close()
            raise

    def _apply_stealth_scripts(self):
        self._script_installer.install(self.context, ALL_SCRIPTS)

    def save_storage(self, path: str = "auth.json"):
        """Persist storage state with owner-only permissions."""
        if self.context is None:
            raise RuntimeError("launch() must be called before save_storage()")
        state = self.context.storage_state()
        write_private_json(path, state)
        return state

    def close(self):
        try:
            if self.context is not None:
                self.context.close()
        finally:
            try:
                if self.browser is not None:
                    self.browser.close()
            finally:
                if self.playwright is not None:
                    self.playwright.stop()
                self.context = None
                self.browser = None
                self.page = None
                self.playwright = None

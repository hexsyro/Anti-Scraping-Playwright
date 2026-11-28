"""Regression tests for the security and dependency upgrades."""

import json
import os
import stat
import tomllib
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from anti_scraping_playwright.proxy import CleanSessionManager, ProxyServer
from anti_scraping_playwright.scraper import AntiBlockingScraper, ScraperConfig
from anti_scraping_playwright.stealth import StealthContext


def _assert_owner_only(path: Path) -> None:
    mode = stat.S_IMODE(path.stat().st_mode)
    assert mode & 0o077 == 0, f"credentials are accessible to other users: {mode:o}"


def test_config_defaults_to_verified_tls_and_no_extra_args():
    config = ScraperConfig()

    assert config.verify_ssl is True
    assert config.extra_browser_args == ()


@pytest.mark.parametrize(
    "verify_ssl, expected",
    [(True, False), (False, True)],
)
def test_stealth_context_tls_option(verify_ssl, expected):
    browser = Mock()
    scraper = AntiBlockingScraper(ScraperConfig(verify_ssl=verify_ssl))

    scraper.create_stealth_context(browser)

    assert browser.new_context.call_args.kwargs["ignore_https_errors"] is expected


@pytest.mark.parametrize(
    "verify_ssl, expected",
    [(True, False), (False, True)],
)
def test_clean_session_tls_option(verify_ssl, expected):
    browser = Mock()
    manager = CleanSessionManager(
        [ProxyServer("http://proxy.example:8080")],
        user_agents=["fixture-agent"],
        verify_ssl=verify_ssl,
    )

    manager.create_clean_session(browser)

    assert manager.verify_ssl is verify_ssl
    assert browser.new_context.call_args.kwargs["ignore_https_errors"] is expected


@contextmanager
def _patched_driver():
    playwright = Mock()
    driver = Mock()
    driver.start.return_value = playwright
    with (
        patch("anti_scraping_playwright.stealth.sync_playwright", Mock(return_value=driver)),
        patch("anti_scraping_playwright.stealth.require_playwright"),
    ):
        yield playwright


def test_stealth_launch_drops_insecure_flags():
    with _patched_driver() as playwright:
        stealth = StealthContext()
        stealth.launch()
        args = playwright.chromium.launch.call_args.kwargs["args"]
        options = playwright.chromium.launch.return_value.new_context.call_args.kwargs
        stealth.close()

    assert "--no-sandbox" not in args
    assert "--disable-infobars" not in args
    assert "--disable-blink-features=AutomationControlled" in args
    assert options["ignore_https_errors"] is False


def test_no_sandbox_is_opt_in_only():
    with _patched_driver() as playwright:
        stealth = StealthContext(extra_browser_args=["--no-sandbox"])
        stealth.launch()
        args = playwright.chromium.launch.call_args.kwargs["args"]
        stealth.close()

    assert "--no-sandbox" in args


@pytest.mark.parametrize("args", [[1], ["valid", ""], "--no-sandbox"])
def test_invalid_extra_browser_args_are_rejected(args):
    with pytest.raises(ValueError, match="extra_browser_args"):
        ScraperConfig(extra_browser_args=args)


def test_extra_browser_args_are_merged_with_caller_args():
    browser = Mock()
    playwright = Mock()
    playwright.chromium.launch.return_value = browser

    @contextmanager
    def fake_sync_playwright():
        yield playwright

    scraper = AntiBlockingScraper(
        ScraperConfig(enable_human_behavior=False, extra_browser_args=("--custom",))
    )
    with (
        patch("anti_scraping_playwright.scraper.sync_playwright", fake_sync_playwright),
        patch("anti_scraping_playwright.scraper.require_playwright"),
    ):
        result = scraper.scrape_with_rotation(
            ["https://example.com"], lambda page, url: "ok", args=["--caller"]
        )

    assert result == ["ok"]
    assert playwright.chromium.launch.call_args.kwargs["args"] == [
        "--disable-blink-features=AutomationControlled",
        "--caller",
        "--custom",
    ]


def test_cookies_are_saved_owner_only(tmp_path):
    manager = CleanSessionManager([ProxyServer("http://proxy.example:8080")])
    context = Mock()
    cookies = [{"name": "session", "value": "secret", "domain": "example.com"}]
    context.cookies.return_value = cookies

    target = tmp_path / "cookies.json"
    assert manager.save_cookies(context, str(target)) == cookies
    assert json.loads(target.read_text(encoding="utf-8")) == cookies
    if os.name != "nt":  # Windows ignores most POSIX permission bits
        _assert_owner_only(target)

    manager.load_cookies(context, str(target))
    context.add_cookies.assert_called_once_with(cookies)


def test_cookies_can_stay_in_memory(tmp_path):
    manager = CleanSessionManager([ProxyServer("http://proxy.example:8080")])
    context = Mock()
    context.cookies.return_value = [{"name": "session", "value": "secret"}]

    assert manager.save_cookies(context) == context.cookies.return_value
    assert list(tmp_path.iterdir()) == []


def test_stealth_storage_state_is_saved_owner_only(tmp_path):
    stealth = StealthContext()
    stealth.context = Mock()
    state = {"cookies": [{"name": "auth", "value": "token"}]}
    stealth.context.storage_state.return_value = state

    target = tmp_path / "auth.json"
    assert stealth.save_storage(str(target)) == state
    stealth.context.storage_state.assert_called_once_with()
    assert json.loads(target.read_text(encoding="utf-8")) == state
    if os.name != "nt":
        _assert_owner_only(target)


def test_cookies_are_not_carried_to_a_different_proxy():
    first = ProxyServer("http://first:8080")
    second = ProxyServer("http://second:8080")
    scraper = AntiBlockingScraper(
        ScraperConfig(proxies=[first, second], clear_cookies=False)
    )
    scraper.last_proxy = first
    scraper.current_proxy_index = 1
    old_context = Mock()
    old_context.storage_state.return_value = {"cookies": [{"name": "session"}]}

    with patch.object(scraper, "create_stealth_context", return_value=Mock()) as create:
        scraper._rotate_context(Mock(), old_context)

    options = create.call_args.kwargs
    assert "storage_state" not in options
    assert options["proxy"] is second
    old_context.close.assert_called_once_with()


def test_cookies_are_preserved_when_proxy_is_unchanged():
    proxy = ProxyServer("http://same:8080")
    scraper = AntiBlockingScraper(ScraperConfig(proxies=[proxy], clear_cookies=False))
    scraper.last_proxy = proxy
    old_context = Mock()
    state = {"cookies": [{"name": "session"}]}
    old_context.storage_state.return_value = state

    with patch.object(scraper, "create_stealth_context", return_value=Mock()) as create:
        scraper._rotate_context(Mock(), old_context)

    assert create.call_args.kwargs["storage_state"] == state


def test_dependency_floors_declare_secure_versions():
    root = Path(__file__).resolve().parents[1]
    metadata = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))

    assert "playwright>=1.65.1,<2" in metadata["project"]["dependencies"]
    assert "pytest>=9.2" in metadata["project"]["optional-dependencies"]["dev"]
    requirements = (root / "requirements.txt").read_text(encoding="utf-8")
    assert "playwright>=1.65.1,<2" in requirements

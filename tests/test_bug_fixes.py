"""Regressions for the bug hunt after the security/tooling upgrade."""

import io
import json
import os
import stat
from contextlib import contextmanager
from unittest.mock import MagicMock, Mock, patch

import pytest

from anti_scraping_playwright._compat import safe_print, write_private_json
from anti_scraping_playwright.behavior import HumanBehavior
from anti_scraping_playwright.fingerprint import run as run_fingerprint
from anti_scraping_playwright.honeypot import HoneypotDetector, HoneypotElement
from anti_scraping_playwright.mouse import human_mouse_move, move_to_element
from anti_scraping_playwright.proxy import CleanSessionManager
from anti_scraping_playwright.scraper import AntiBlockingScraper, ProxyServer, ScraperConfig
from anti_scraping_playwright.stealth import StealthContext
from anti_scraping_playwright.user_agents import UserAgentRotator


@contextmanager
def _fake_playwright():
    browser = Mock()
    playwright = Mock()
    playwright.chromium.launch.return_value = browser
    playwright.firefox.launch.return_value = browser
    playwright.webkit.launch.return_value = browser

    @contextmanager
    def fake_sync_playwright():
        yield playwright

    with (
        patch("anti_scraping_playwright.scraper.sync_playwright", fake_sync_playwright),
        patch("anti_scraping_playwright.scraper.require_playwright"),
        patch("anti_scraping_playwright.scraper.time.sleep"),
    ):
        yield playwright, browser


def _tor_connection(replies):
    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.sent = []
    connection.sendall.side_effect = lambda data: connection.sent.append(data)

    @contextmanager
    def fake_makefile(mode):
        stream = io.BytesIO(b"".join(replies))
        try:
            yield stream
        finally:
            stream.close()

    connection.makefile.side_effect = fake_makefile
    return connection


def test_proxy_requires_both_or_neither_credential():
    ProxyServer("http://p:8080")
    ProxyServer("http://p:8080", "user", "pass")
    with pytest.raises(ValueError, match="together"):
        ProxyServer("http://p:8080", username="user")
    with pytest.raises(ValueError, match="together"):
        ProxyServer("http://p:8080", password="pass")


def test_positional_config_fields_keep_their_original_meaning():
    config = ScraperConfig(
        [], False, 9050, 9051, False, [], True, (50, 150), (0.5, 2.0),
        (1.0, 3.0), True, 10, True, True, True, True, True, True,
        False, "chromium", 7,
    )
    assert config.max_retries == 7
    assert config.verify_ssl is True
    assert config.extra_browser_args == ()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"retry_backoff": 5.0, "max_retry_backoff": 2.0},
        {"tor_port": 65536},
        {"tor_control_port": 0},
        {"navigation_timeout": "30000"},
        {"typing_speed_range": (50.5, 150)},
        {"extra_browser_args": "--no-sandbox"},
    ],
)
def test_config_rejects_invalid_values(kwargs):
    with pytest.raises(ValueError):
        ScraperConfig(**kwargs)


def test_human_behavior_rejects_float_typing_range():
    with pytest.raises(ValueError, match="integers"):
        HumanBehavior(typing_speed_range=(50.5, 150))


def test_retry_backoff_never_exceeds_the_configured_cap():
    scraper = AntiBlockingScraper(
        ScraperConfig(
            enable_human_behavior=False,
            max_retries=3,
            retry_backoff=2.0,
            max_retry_backoff=5.0,
        )
    )
    with (
        _fake_playwright(),
        patch.object(scraper, "navigate", side_effect=RuntimeError("nope")),
        patch("anti_scraping_playwright.scraper.random.uniform", return_value=1.2),
        patch("anti_scraping_playwright.scraper.time.sleep") as sleep,
    ):
        results = scraper.scrape_with_rotation(["https://example.com"], lambda p, u: "ok")

    assert results == [None]
    assert [call.args[0] for call in sleep.call_args_list] == [2.4, 4.8]


def test_failover_failure_does_not_abort_the_batch():
    proxies = [ProxyServer("http://a:8080"), ProxyServer("http://b:8080")]
    scraper = AntiBlockingScraper(
        ScraperConfig(
            proxies=proxies, max_retries=2, enable_human_behavior=False
        )
    )
    with (
        _fake_playwright(),
        patch.object(scraper, "navigate", side_effect=RuntimeError("nope")),
        patch.object(scraper, "_rotate_context", side_effect=RuntimeError("dead proxy")),
    ):
        results = scraper.scrape_with_rotation(
            ["https://one.example", "https://two.example"], lambda p, u: "ok"
        )

    assert results == [None, None]


def test_cooled_down_proxy_becomes_eligible_again():
    first = ProxyServer("http://first:8080")
    second = ProxyServer("http://second:8080")
    scraper = AntiBlockingScraper(ScraperConfig(proxies=[first, second]))
    scraper.record_proxy_result(first, False)

    with patch("anti_scraping_playwright.scraper.time.monotonic", return_value=1e6):
        assert scraper._get_next_proxy() is first

    assert scraper.proxy_health[scraper._proxy_key(first)] == 1.0


def test_same_server_different_credentials_have_independent_health():
    first = ProxyServer("http://p:8080", "u1", "p1")
    second = ProxyServer("http://p:8080", "u2", "p2")
    scraper = AntiBlockingScraper(ScraperConfig(proxies=[first, second]))
    scraper.record_proxy_result(first, False)

    assert scraper.proxy_health[scraper._proxy_key(first)] == 0.5
    assert scraper.proxy_health.get(scraper._proxy_key(second), 1.0) == 1.0
    assert scraper._get_next_proxy(
        exclude_proxies={scraper._proxy_key(first)}
    ) is second


def test_tor_control_rejects_failed_authentication():
    scraper = AntiBlockingScraper(ScraperConfig(use_tor=True))
    connection = _tor_connection([b"515 Authentication failed\r\n"])
    with (
        patch("anti_scraping_playwright.scraper.socket.create_connection", return_value=connection),
        patch.object(scraper, "_tor_control_cookie_path", return_value=None),
    ):
        assert scraper.renew_tor_identity() is False
    assert b"SIGNAL NEWNYM" not in b"".join(connection.sent)


def test_tor_control_accepts_successful_responses():
    scraper = AntiBlockingScraper(ScraperConfig(use_tor=True))
    connection = _tor_connection([b"250 OK\r\n", b"250 OK\r\n", b"250 closing\r\n"])
    with (
        patch("anti_scraping_playwright.scraper.socket.create_connection", return_value=connection),
        patch.object(scraper, "_tor_control_cookie_path", return_value=None),
    ):
        assert scraper.renew_tor_identity() is True
    assert any(b"SIGNAL NEWNYM" in sent for sent in connection.sent)


def test_tor_renewal_drops_preserved_cookies():
    scraper = AntiBlockingScraper(
        ScraperConfig(use_tor=True, clear_cookies=False, tor_renew_on_rotation=True)
    )
    old_context = Mock()
    with (
        patch.object(scraper, "renew_tor_identity", return_value=True),
        patch.object(scraper, "create_stealth_context", return_value=Mock()) as create,
    ):
        scraper._rotate_context(Mock(), old_context)

    old_context.storage_state.assert_not_called()
    assert "storage_state" not in create.call_args.kwargs


def test_persistent_profile_rejects_storage_state_before_launch():
    driver = Mock()
    with (
        patch("anti_scraping_playwright.stealth.sync_playwright", Mock(return_value=driver)),
        patch("anti_scraping_playwright.stealth.require_playwright") as require,
    ):
        with pytest.raises(ValueError, match="storage_state"):
            StealthContext(user_data_dir="profile", storage_state="auth.json").launch()
    driver.start.assert_not_called()
    require.assert_not_called()


def test_persistent_profile_reuses_existing_page():
    driver = Mock()
    playwright = driver.start.return_value
    initial_page = Mock()
    playwright.chromium.launch_persistent_context.return_value.pages = [initial_page]
    with (
        patch("anti_scraping_playwright.stealth.sync_playwright", Mock(return_value=driver)),
        patch("anti_scraping_playwright.stealth.require_playwright"),
    ):
        stealth = StealthContext(user_data_dir="profile")
        assert stealth.launch() is initial_page
        context = playwright.chromium.launch_persistent_context.return_value
        context.new_page.assert_not_called()
        stealth.close()


def test_repeated_launch_closes_the_previous_driver():
    driver = Mock()
    with (
        patch("anti_scraping_playwright.stealth.sync_playwright", Mock(return_value=driver)),
        patch("anti_scraping_playwright.stealth.require_playwright"),
    ):
        stealth = StealthContext()
        stealth.launch()
        stealth.launch()
        stealth.close()
    assert driver.start.call_count == 2
    assert driver.start.return_value.stop.call_count == 2


@pytest.mark.parametrize("factory", [
    lambda: ScraperConfig(extra_browser_args="--no-sandbox"),
    lambda: StealthContext(extra_browser_args="--no-sandbox"),
    lambda: run_fingerprint(extra_browser_args="--no-sandbox"),
])
def test_browser_args_reject_bare_strings(factory):
    with pytest.raises(ValueError, match="sequence of strings"):
        factory()


def test_non_chromium_launches_do_not_receive_chromium_flags():
    scraper = AntiBlockingScraper(
        ScraperConfig(browser_type="firefox", extra_browser_args=("--no-sandbox",))
    )
    with _fake_playwright() as (playwright, _):
        scraper.scrape_with_rotation(
            ["https://example.com"], lambda p, u: "ok", args=["--caller"]
        )
    assert playwright.firefox.launch.call_args.kwargs["args"] == ["--caller"]
    playwright.chromium.launch.assert_not_called()


def test_storage_clearance_continues_after_a_page_error():
    manager = CleanSessionManager([ProxyServer("http://p:8080")])
    bad_page, good_page = Mock(), Mock()
    bad_page.evaluate.side_effect = RuntimeError("about:blank is restricted")
    context = Mock()
    context.pages = [bad_page, good_page]

    manager.clear_context_data(context)

    good_page.evaluate.assert_called_once()


def test_short_mouse_move_still_reaches_the_target():
    page = Mock()
    with (
        patch("anti_scraping_playwright.mouse.random.randint", return_value=0),
        patch("anti_scraping_playwright.mouse.random.uniform", return_value=0.0),
        patch("anti_scraping_playwright.mouse.time.sleep"),
    ):
        human_mouse_move(page, (0, 0), (100, 100), duration=0.01)
    assert page.mouse.move.call_args.args == (100.0, 100.0)


def test_move_to_element_uses_the_first_match():
    page = Mock()
    page.viewport_size = {"width": 1280, "height": 720}
    locator = page.locator.return_value
    locator.first.bounding_box.return_value = {"x": 10, "y": 10, "width": 100, "height": 20}
    with (
        patch("anti_scraping_playwright.mouse.human_mouse_move"),
        patch("anti_scraping_playwright.mouse.human_click"),
    ):
        move_to_element(page, "a")
    page.locator.assert_called_once_with("a")
    locator.first.bounding_box.assert_called_once_with()


def test_user_agent_override_is_not_a_duplicate_keyword():
    browser = Mock()
    UserAgentRotator().create_context(browser, user_agent="custom-agent")
    assert browser.new_context.call_args.kwargs == {"user_agent": "custom-agent"}


def test_safe_print_sanitizes_separator_and_ending():
    class LegacyStream(io.StringIO):
        encoding = "cp1252"

    stream = LegacyStream()
    safe_print("a", "b", sep="→", end="!", file=stream)
    assert stream.getvalue() == "a->b!"


def test_private_json_hardens_an_existing_file(tmp_path):
    target = tmp_path / "cookies.json"
    target.write_text("old secret", encoding="utf-8")
    if os.name != "nt":
        target.chmod(0o644)

    with patch("anti_scraping_playwright._compat._restrict_windows_acl") as acl:
        write_private_json(str(target), {"name": "session"})

    assert json.loads(target.read_text(encoding="utf-8")) == {"name": "session"}
    assert list(tmp_path.glob(".*.tmp")) == []
    if os.name == "nt":
        assert acl.called  # POSIX chmod alone is insufficient on Windows
    else:
        assert stat.S_IMODE(target.stat().st_mode) & 0o077 == 0


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlinks")
def test_private_json_replaces_a_symlink(tmp_path):
    outside = tmp_path / "outside.json"
    outside.write_text("do not touch", encoding="utf-8")
    target = tmp_path / "cookies.json"
    target.symlink_to(outside)

    write_private_json(str(target), {"name": "session"})

    assert outside.read_text(encoding="utf-8") == "do not touch"
    assert target.is_file() and not target.is_symlink()
    assert json.loads(target.read_text(encoding="utf-8")) == {"name": "session"}


def test_honeypot_report_is_written_as_utf8(tmp_path):
    detector = HoneypotDetector()
    detector.detected_honeypots = [
        HoneypotElement("#trap", "input", "理由: 🚫", 0.0, "秘密")
    ]
    target = tmp_path / "report.json"

    detector.save_report(str(target))

    report = json.loads(target.read_text(encoding="utf-8"))
    assert report["honeypots"][0]["text"] == "秘密"

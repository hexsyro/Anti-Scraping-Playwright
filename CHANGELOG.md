# Changelog

All notable changes to this project are documented in this file.

## [Unreleased]

### Security
- TLS verification is now enabled by default (`ScraperConfig.verify_ssl`,
  `CleanSessionManager.verify_ssl`, `StealthContext.verify_ssl`). Set
  `verify_ssl=False` explicitly only when you accept MITM risk.
- Removed hardcoded `--no-sandbox` and `--disable-infobars` Chromium flags from
  `StealthContext` and the fingerprint runner. Container users can opt in via
  `extra_browser_args` / `extra_browser_args=`.
- Cookie and `storage_state` files are written atomically with owner-only
  permissions (best-effort DACL on Windows) and explicit UTF-8 encoding;
  in-memory saving is available with `filepath=None`.
- Session cookies are no longer carried over when rotation switches to a
  different exit proxy, avoiding IP/identity correlation.
- Raised the minimum Playwright version to `1.65.1` to avoid the vulnerable
  bundled Node.js runtime (CVE-2026-111497).

### Changed
- Dropped Python 3.10 (EOL 2026-10-01); CI now covers 3.11–3.14 and requires
  Python >=3.11. Raised pytest and Ruff minimum versions.
- Upgraded CI actions to `checkout@v7` / `setup-python@v7`, added read-only
  permissions and pip caching.
- Refreshed SECURITY.md: private vulnerability reporting, 90-day coordinated
  disclosure, and a supported-version policy that matches actual releases.

### Fixed
- Credential files are now written via a 0600 temp file and atomic rename, so an
  existing world-readable file is never briefly exposed and symlinks are not
  followed; Windows applies a best-effort owner-only DACL via `icacls`.
- Retry backoff is capped *after* jitter, so sleeps never exceed
  `max_retry_backoff`; a proxy rotation failure now records `None` for the URL and
  continues with the remaining URLs instead of aborting the batch.
- Failed proxies recover after their cooldown expires instead of being
  blacklisted forever; health, cooldown and failover exclusion are keyed by the
  full proxy identity so two credentials on the same server can be tried
  independently.
- Tor identity renewal now validates control-port replies (and uses the control
  cookie when available), returning `False` on authentication/command failure and
  dropping preserved cookies when the circuit actually changes.
- `StealthContext` rejects the unsupported `user_data_dir` + `storage_state`
  combination before launching, reuses the initial persistent-profile page, and
  cleans up a previous session before a second `launch()`.
- Browser argument validation is consistent across `ScraperConfig`,
  `StealthContext`, `fingerprint.run()` and `scrape_with_rotation()`; bare
  strings are rejected and Chromium-only flags are not passed to Firefox/WebKit.
- New `verify_ssl`/`extra_browser_args` config fields were moved to the end of
  `ScraperConfig` so positional callers keep their original field bindings.
- Partial proxy credentials are rejected early; numeric config validation now
  covers `max_retry_backoff`, Tor port ranges, `navigation_timeout` types and
  integer typing speeds.
- `clear_context_data()` continues clearing other pages when one page rejects
  storage access; honeypot reports are written as UTF-8.
- `move_to_element()` handles multi-match selectors, short mouse movements reach
  their target, `UserAgentRotator.create_context()` accepts a caller-supplied
  user agent, and `safe_print()` sanitizes `sep`/`end` as well as values.
- `examples/exercise.py` now calls the real `scrape_with_rotation()` API instead of
  the non-existent `scrape_single()`; numeric Hacker News IDs use an attribute
  selector, pagination no longer navigates twice, and browser cleanup is in a
  `finally` block.
- Stealth and anti-fingerprinting init scripts are installed once per browser
  context instead of on every navigation, preventing duplicate-script errors and
  fingerprint inconsistencies. Scripts are also safe on tainted/WebGL canvases,
  WebGL2, and preserve an existing `window.chrome` object.
- Honeypot filtering now checks each matched element directly, so it works with
  qualified selectors such as `a.titlelink`; pattern checks no longer flag every
  non-focusable element or ordinary `url`/`website` field names.
- `StealthContext(user_data_dir=...)` now uses `launch_persistent_context()` so
  profiles actually persist; failed launches no longer leak the driver.
- `safe_click()`, `human_click()`, `human_type()` and behavior helpers resolve a
  single element with `.first` and use the non-deprecated `press_sequentially()`.
- Proxy health/cooldown/failover no longer reuse failing proxies or drift their
  round-robin cursor, and all-unhealthy pools no longer silently retry dead hosts.
- `ScraperConfig` construction no longer mutates the caller's proxy/user-agent
  lists; Tor identity can be renewed over the control port on rotation.
- All numeric config options are validated, including retry/backoff, circuit
  breaker, cooldown, navigation timeout, request count and Tor ports.
- Browser/context cleanup on scraper and exercise failures; viewport and mouse
  coordinate edge cases (negative coordinates, zero-size viewports, out-of-range
  positions) no longer raise.
- Playwright imports are guarded across every module so the package, config and
  tests work without Playwright installed; browser entry points raise an
  actionable error instead of `ImportError`.
- Console output uses a `safe_print()` helper with ASCII fallbacks, avoiding
  `UnicodeEncodeError` on legacy Windows consoles.
- Consolidated duplicate `HoneypotDetector`/`ProxyServer` definitions and
  expanded root-package exports.

### Added
- Regression tests for scraper reliability, honeypot filtering, stealth context,
  compatibility, config validation and an example smoke test.

### Changed
- Refreshed `README.md`, `architecture.txt`, `docs/structure.md`, metadata and
  dependencies to match the packaged 2.0 layout; `docs/structure.md` is now UTF-8.
- Pinned the Ruff lint rule set and target version in `pyproject.toml` and bounded
  the dev dependency to `<1`, so newer Ruff releases with expanded default rules
  no longer break CI unexpectedly.

## [2.0.0] - 2026-11-04

### Added
- Packaged the project with `pyproject.toml` and a top-level package entry point.
- Centralized version metadata (`__version__ = "2.0.0"`).
- Release notes and changelog tracking for major updates.
- Retry logic with exponential backoff and proxy failover.
- Circuit breaker and adaptive delays for reliability.
- Proxy health scoring and selection.
- Configuration validation via `__post_init__`.
- Test suite for configuration validation.

### Changed
- Updated supported-version policy in `SECURITY.md` to include the 2.0.x line.
- Refreshed project metadata and documentation for the major 2.0 release.
- Playwright import made optional for config-only/test usage.

### Notes
- This release follows a major update to the Anti-Scraping Playwright toolkit.

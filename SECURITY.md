# Security Policy

## Supported Versions

| Version | Supported          |
| ------- | ------------------ |
| 2.0.x   | :white_check_mark: |
| 1.0.x   | :x: (no released 1.0.x line; superseded by 2.x) |

Only the current 2.x line receives security fixes. Users on older code should
upgrade before reporting issues.

## Reporting a Vulnerability

Please use GitHub's private vulnerability reporting rather than opening a public
issue:

**https://github.com/hexsyro/Anti-Scraping-Playwright/security/advisories/new**

Include:

- Description of the vulnerability
- Steps to reproduce (a minimal script is ideal)
- Affected versions and configuration
- Potential impact

Please do not disclose the issue publicly until a fix has been released. We
follow coordinated disclosure and ask reporters to allow 90 days before public
disclosure, or longer if an exploit is being actively used.

## Response Timeline

- We aim to acknowledge reports within 48 hours.
- We will confirm the affected versions and share a remediation timeline within
  7 days.
- Security fixes are released as patch versions for the supported 2.x line.

## Dependency Security

The minimum Playwright version is `1.65.1`: earlier releases bundle a Node.js
runtime affected by CVE-2026-111497 (Node2Shell). Keep browser binaries in sync
with the installed Playwright version (`python -m playwright install chromium`).

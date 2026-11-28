"""Cross-platform output helpers and optional-dependency guards."""

from __future__ import annotations

import getpass
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Tuple

# Characters used by the toolkit that are not representable in legacy Windows
# console encodings such as cp1252.
_UNICODE_FALLBACKS = {
    "\u2192": "->",   # arrow used by navigate()
    "\u2713": "[OK]",
    "\u2717": "[X]",
    "\u26a0": "[WARN]",
    "\u2705": "[OK]",
    "\u274c": "[FAIL]",
    "\u2b50": "*",
    "\U0001f504": "[ROTATE]",
    "\U0001f6d1": "[STOP]",
    "\U0001f50d": "[SCAN]",
    "\U0001f517": "[LINK]",
    "\U0001f4c0": "[PAGE]",
    "\U0001f4dd": "[WRITE]",
    "\U0001f44d": "[OK]",
    "\U0001f680": "[GO]",
    "\U0001f389": "[DONE]",
    "\U0001f4a1": "*",
    "\u2500": "-",
    "\u2550": "=",
    "\u2551": "|",
    "\u2554": "+",
    "\u2557": "+",
    "\u255a": "+",
    "\u255d": "+",
    "\u2502": "|",
    "\ufe0f": "",  # variation selector
}


def configure_stdio() -> None:
    """Best-effort UTF-8 reconfiguration of stdout/stderr.

    Some environments (notably Windows consoles using cp1252) cannot encode the
    status glyphs used by this package.  ``safe_print`` handles those cases, but
    reconfiguring also protects user code that prints toolkit messages.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError, TypeError):  # pragma: no cover - exotic streams
            pass


def _ascii_safe(value: Any, encoding: str) -> Any:
    if not isinstance(value, str):
        return value
    try:
        value.encode(encoding)
        return value
    except UnicodeEncodeError:
        pass
    for original, replacement in _UNICODE_FALLBACKS.items():
        value = value.replace(original, replacement)
    return value.encode("ascii", "replace").decode("ascii")


def safe_print(*values: Any, **kwargs: Any) -> None:
    """``print`` that never raises ``UnicodeEncodeError`` on legacy consoles."""
    stream = kwargs.get("file") or sys.stdout
    encoding = getattr(stream, "encoding", None) or "ascii"
    printed = [_ascii_safe(value, encoding) for value in values]
    # Separators and line endings can contain the same unencodable glyphs.
    for key in ("sep", "end"):
        if key in kwargs and kwargs[key] is not None:
            kwargs[key] = _ascii_safe(kwargs[key], encoding)
    print(*printed, **kwargs)


_PRIVATE_FILE_MODE = 0o600


def normalize_browser_args(value: Any, name: str = "browser arguments") -> Tuple[str, ...]:
    """Validate a sequence of browser flags, rejecting bare strings.

    A bare string such as ``"--no-sandbox"`` would otherwise be split into one
    argument per character by ``tuple()``.
    """
    if isinstance(value, (str, bytes)):
        raise ValueError(f"{name} must be a sequence of strings, not a single string")
    try:
        items = tuple(value)
    except TypeError as exc:
        raise ValueError(f"{name} must be a sequence of strings") from exc
    if not all(isinstance(item, str) and item for item in items):
        raise ValueError(f"{name} must contain only non-empty strings")
    return items


def _restrict_file_permissions(path: Path) -> None:
    """Best-effort POSIX owner-only permissions; some filesystems ignore chmod."""
    try:
        path.chmod(_PRIVATE_FILE_MODE)
    except (OSError, NotImplementedError):  # pragma: no cover - platform-specific
        pass


def _restrict_windows_acl(path: Path) -> None:
    """Best-effort NTFS ACL: remove inheritance, grant only the current user."""
    if os.name != "nt":  # pragma: no cover - Windows-only branch
        return
    username = os.environ.get("USERNAME") or getpass.getuser()
    try:
        subprocess.run(
            [
                "icacls", str(path), "/inheritance:r", "/grant:r",
                f"{username}:(F)",
            ],
            check=False,
            capture_output=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):  # pragma: no cover - best effort
        pass


def write_private_json(path: str, payload: Any) -> None:
    """Atomically write credential-bearing JSON with owner-only permissions.

    A temporary file is created in the destination directory with mode 0600,
    then atomically renamed. This avoids exposing secrets during writes to an
    existing world-readable file and avoids following pre-placed symlinks.
    On Windows an explicit DACL is applied best-effort because ``chmod`` alone
    cannot remove inherited ACL entries.
    """
    target = Path(path).expanduser()
    if target.is_dir():
        raise ValueError(f"refusing to write credentials to a directory: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)

    descriptor, temp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent), text=True
    )
    temp_path = Path(temp_name)
    try:
        try:
            os.fchmod(descriptor, _PRIVATE_FILE_MODE)
        except (AttributeError, OSError, NotImplementedError):  # pragma: no cover
            pass
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            descriptor = -1  # ownership transferred to the stream
            json.dump(payload, stream, indent=2)
        _restrict_file_permissions(temp_path)
        _restrict_windows_acl(temp_path)
        os.replace(temp_path, target)
        _restrict_file_permissions(target)
        _restrict_windows_acl(target)
    except BaseException:
        if descriptor >= 0:
            os.close(descriptor)
        try:
            temp_path.unlink()
        except OSError:  # pragma: no cover - already replaced or removed
            pass
        raise


def read_private_json(path: str) -> Any:
    """Read JSON produced by :func:`write_private_json` with explicit UTF-8."""
    target = Path(path).expanduser()
    with target.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def require_playwright() -> None:
    """Raise an actionable error when the optional Playwright dependency is absent."""
    try:
        import playwright  # noqa: F401
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise RuntimeError(
            "Playwright is required for browser operations. Install it with "
            "`pip install playwright` and then `python -m playwright install chromium`."
        ) from exc

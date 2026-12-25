"""Keys from a local ``.env`` file, so they are typed once and never committed (``.env`` is git-ignored).

Only ``OMNISEARCH_KEY_*`` entries are read. Real environment variables take precedence over the file.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_NAME = re.compile(r"^OMNISEARCH_KEY_[A-Z0-9_]+$")
_REPO = Path(__file__).resolve().parents[4]


def env_paths() -> list[Path]:
    override = os.environ.get("OMNISEARCH_ENV_FILE")
    return [Path(override)] if override else [_REPO / "backend" / ".env", _REPO / ".env"]


def _read(path: Path) -> str:
    try:
        raw = path.read_bytes()
    except OSError:
        return ""
    # Windows PowerShell 5 redirection writes UTF-16; Notepad may add a UTF-8 BOM.
    encoding = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    return raw.decode(encoding, errors="replace")


def load_keys(paths: list[Path] | None = None) -> dict[str, str]:
    out: dict[str, str] = {}
    for path in paths if paths is not None else env_paths():
        for line in _read(path).splitlines():
            name, sep, value = line.strip().partition("=")
            name = name.removeprefix("export ").strip()
            value = value.strip().strip("\"'")
            if sep and _NAME.match(name) and value:
                out[name] = value  # later files win: the repository root .env is read last
    return out


def key_from_input(value: str) -> str:
    """Accept a bare key, or a connection URL with the key in its path such as ``https://host/<key>/mcp``."""
    value = value.strip()
    match = re.fullmatch(r"https://[^/\s]+/([A-Za-z0-9_-]{16,})/(?:v\d+/)?mcp/?", value)
    return match.group(1) if match else value


def save_key(name: str, value: str, path: Path | None = None) -> Path:
    if not _NAME.match(name):
        raise ValueError("not a key variable name")
    value = key_from_input(value)
    if "://" in value:
        raise ValueError("That is a web address without a key in it")
    if not value or not value.isprintable() or any(c.isspace() for c in value):  # Ctrl+V can arrive as a control character
        raise ValueError("The key is empty or has spaces or control characters. Paste it with a right-click and try again")
    path = path or env_paths()[-1]
    lines = [ln for ln in _read(path).splitlines() if not ln.strip().removeprefix("export ").startswith(f"{name}=")]
    path.write_text("\n".join([*lines, f"{name}={value}"]) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass  # not supported on every filesystem
    return path

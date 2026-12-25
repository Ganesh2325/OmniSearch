"""Keys from a local ``.env`` file, so they are typed once and never committed (``.env`` is git-ignored).

People write keys in different ways, so this accepts the common variable names, a pasted connection URL, and a
file that Notepad saved as ``.env.txt``. Nothing else in the file is read. Real environment variables win.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path

_NAME = re.compile(r"^OMNISEARCH_KEY_[A-Z0-9_]+$")
_REPO = Path(__file__).resolve().parents[4]
_SERP_LINK = re.compile(r"https://mcp\.serpapi\.com/([A-Za-z0-9_-]{16,})/mcp/?")
SERP = "OMNISEARCH_KEY_SERPAPI"
ALIASES = {
    "SERPAPI_API_KEY": SERP, "SERPAPI_KEY": SERP, "SERPAPI": SERP, "SERP_API_KEY": SERP,
    "FIRECRAWL_API_KEY": "OMNISEARCH_KEY_FIRECRAWL", "YDC_API_KEY": "OMNISEARCH_KEY_YOU", "YOU_API_KEY": "OMNISEARCH_KEY_YOU",
    "EXA_API_KEY": "OMNISEARCH_KEY_EXA", "TAVILY_API_KEY": "OMNISEARCH_KEY_TAVILY", "PARALLEL_API_KEY": "OMNISEARCH_KEY_PARALLEL",
}


def env_paths() -> list[Path]:
    override = os.environ.get("OMNISEARCH_ENV_FILE")
    if override:
        return [Path(override)]
    backend = _REPO / "backend"
    return [backend / ".env.txt", _REPO / ".env.txt", backend / ".env", _REPO / ".env"]  # later files win


def _read(path: Path) -> str:
    try:
        raw = path.read_bytes()
    except OSError:
        return ""
    # Windows PowerShell 5 redirection writes UTF-16; Notepad may add a UTF-8 BOM.
    encoding = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    return raw.decode(encoding, errors="replace")


def key_from_input(value: str) -> str:
    """Accept a bare key, or a connection URL with the key in its path such as ``https://host/<key>/mcp``."""
    value = value.strip()
    match = re.fullmatch(r"https://[^/\s]+/([A-Za-z0-9_-]{16,})/(?:v\d+/)?mcp/?", value)
    return match.group(1) if match else value


def keys_from_mapping(values: Mapping[str, str]) -> dict[str, str]:
    """Recognised keys under their canonical names. A canonical name beats an alias."""
    out: dict[str, str] = {}
    ordered = sorted(values.items(), key=lambda item: bool(_NAME.match(item[0])))
    for name, value in ordered:
        target = name if _NAME.match(name) else ALIASES.get(name.upper())
        value = key_from_input(value.strip().strip("\"'"))
        if target and value and "://" not in value:
            out[target] = value
    return out


def _parse(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#"):
            continue
        name, sep, value = line.partition("=")
        name = name.removeprefix("export ").strip()
        link = _SERP_LINK.fullmatch(line.strip("\"' "))
        if link:  # the SerpApi link pasted on a line of its own
            values[SERP] = link.group(1)
        elif sep:
            values[name] = value.strip()
    return values


def keys_from_text(text: str) -> dict[str, str]:
    """Recognised keys in pasted ``NAME=value`` lines."""
    return keys_from_mapping(_parse(text.lstrip("\ufeff")))


def load_keys(paths: list[Path] | None = None) -> dict[str, str]:
    out: dict[str, str] = {}
    for path in paths if paths is not None else env_paths():
        out.update(keys_from_mapping(_parse(_read(path))))
    return out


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
        if path.is_file():  # never change permissions of a device such as /dev/null
            path.chmod(0o600)
    except OSError:
        pass  # not supported on every filesystem
    return path


def rescue_tracked_keys(config: Path | None = None, example: Path | None = None, target: Path | None = None) -> list[str]:
    """Move a key typed into a file that git tracks into ``.env``, so it cannot be committed by accident."""
    config = config or _REPO / "backend" / "config" / "mcp_servers.json"
    example = example or _REPO / ".env.example"
    if target is None and os.environ.get("OMNISEARCH_ENV_FILE") == os.devnull:
        return []  # nowhere to move a key to; leave the files alone
    notes: list[str] = []
    text = _read(config)
    link = _SERP_LINK.search(text)
    if link:
        save_key(SERP, link.group(1), target)
        config.write_text(_SERP_LINK.sub("https://mcp.serpapi.com/mcp", text), encoding="utf-8")
        notes.append(f"Moved the SerpApi key out of {config.name} (a file git tracks) into .env")
    found = keys_from_mapping(_parse(_read(example)))
    if found:
        for name, value in found.items():
            save_key(name, value, target)
        blank = []
        for line in _read(example).splitlines():
            name, sep, _ = line.partition("=")
            is_key = sep and keys_from_mapping(_parse(line))
            blank.append(f"{name}=" if is_key else "" if _SERP_LINK.fullmatch(line.strip()) else line)
        example.write_text("\n".join(blank) + "\n", encoding="utf-8")
        notes.append(f"Moved {len(found)} key(s) out of {example.name} (a file git tracks) into .env")
    return notes

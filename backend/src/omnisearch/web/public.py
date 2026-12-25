"""Settings for running the console on the internet. Off unless a public host name is configured.

Public mode requires an access password (searches spend the owner's keys) and caps searches per day.
"""

from __future__ import annotations

import base64
import binascii
import hmac
from collections.abc import Mapping
from dataclasses import dataclass

MIN_PASSWORD = 12


@dataclass(frozen=True)
class PublicConfig:
    hosts: tuple[str, ...] = ()  # public host names; empty means local only
    password: str = ""
    allow_anonymous: bool = False
    daily_limit: int = 300  # all engine searches per day
    keyed_daily_limit: int = 25  # searches per day that use one of the owner's keys

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> PublicConfig:
        raw = f"{env.get('OMNISEARCH_PUBLIC_HOST', '')},{env.get('RENDER_EXTERNAL_HOSTNAME', '')}"
        hosts = tuple(dict.fromkeys(h.strip().lower() for h in raw.split(",") if h.strip()))

        def number(name: str, default: int) -> int:
            value = env.get(name, "").strip()
            return int(value) if value.isdigit() else default

        return cls(
            hosts=hosts, password=env.get("OMNISEARCH_ACCESS_PASSWORD", "").strip(),
            allow_anonymous=env.get("OMNISEARCH_ALLOW_ANONYMOUS") == "1",
            daily_limit=number("OMNISEARCH_DAILY_LIMIT", cls.daily_limit),
            keyed_daily_limit=number("OMNISEARCH_KEYED_DAILY_LIMIT", cls.keyed_daily_limit),
        )

    @property
    def public(self) -> bool:
        return bool(self.hosts)

    def problem(self) -> str | None:
        """Why the server must not start, if it must not."""
        if self.password and len(self.password) < MIN_PASSWORD:
            return f"OMNISEARCH_ACCESS_PASSWORD must be at least {MIN_PASSWORD} characters."
        if self.public and not self.password and not self.allow_anonymous:
            return ("This server would be open to anyone, who could spend your search keys. Set OMNISEARCH_ACCESS_PASSWORD "
                    f"({MIN_PASSWORD}+ characters), or OMNISEARCH_ALLOW_ANONYMOUS=1 to allow that on purpose.")
        return None

    def authorized(self, header: str | None) -> bool:
        """HTTP Basic auth. Any user name; only the password is checked."""
        if not self.password:
            return True
        scheme, _, encoded = (header or "").partition(" ")
        if scheme.lower() != "basic":
            return False
        try:
            supplied = base64.b64decode(encoded, validate=True).decode("utf-8").partition(":")[2]
        except (binascii.Error, UnicodeDecodeError):
            return False
        return hmac.compare_digest(supplied.encode(), self.password.encode())

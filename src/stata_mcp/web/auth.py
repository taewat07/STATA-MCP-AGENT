"""Short-lived in-memory bearer credentials for the local dashboard."""

from __future__ import annotations

import hmac
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

MAX_TOKEN_TTL = timedelta(hours=8)


@dataclass(frozen=True)
class IssuedToken:
    value: str
    expires_at: datetime


class TokenAuthority:
    """Issue one-process credentials; tokens are never persisted to disk."""

    def __init__(
        self,
        *,
        ttl: timedelta = timedelta(minutes=30),
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if ttl <= timedelta(0) or ttl > MAX_TOKEN_TTL:
            raise ValueError("token TTL must be positive and no longer than 8 hours")
        self._ttl = ttl
        self._now = now or (lambda: datetime.now(UTC))
        self._tokens: dict[str, datetime] = {}

    def issue(self) -> IssuedToken:
        value = secrets.token_urlsafe(32)
        expires_at = self._now() + self._ttl
        self._tokens[value] = expires_at
        return IssuedToken(value=value, expires_at=expires_at)

    def validate(self, candidate: str) -> bool:
        now = self._now()
        valid = False
        expired: list[str] = []
        for value, expires_at in self._tokens.items():
            if expires_at <= now:
                expired.append(value)
            elif hmac.compare_digest(value, candidate):
                valid = True
        for value in expired:
            self._tokens.pop(value, None)
        return valid

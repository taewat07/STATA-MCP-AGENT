"""Recursive redaction for configured secrets and common credential forms."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

REDACTED = "[REDACTED]"
SENSITIVE_KEY_RE = re.compile(
    r"(?:token|secret|password|passwd|api[_-]?key|credential|authorization)", re.I
)
BEARER_RE = re.compile(r"(?i)(\bBearer\s+)[A-Za-z0-9._~+/=-]+")
ASSIGNMENT_RE = re.compile(
    r"(?i)(\b(?:api[_-]?key|token|secret|password|passwd|credential)\b\s*[:=]\s*)"
    r"(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
URL_USERINFO_RE = re.compile(r"(?i)(https?://)[^/@\s:]+:[^/@\s]+@")


@dataclass(frozen=True)
class SecretRedactor:
    secrets: tuple[str, ...] = ()

    @classmethod
    def from_environment(cls) -> SecretRedactor:
        values = tuple(
            value
            for name, value in os.environ.items()
            if SENSITIVE_KEY_RE.search(name) and len(value) >= 6
        )
        return cls(values)

    def redact_text(self, value: str) -> str:
        redacted = value
        for secret in sorted(set(self.secrets), key=len, reverse=True):
            if len(secret) >= 4:
                redacted = redacted.replace(secret, REDACTED)
        redacted = BEARER_RE.sub(rf"\1{REDACTED}", redacted)
        redacted = ASSIGNMENT_RE.sub(rf"\1{REDACTED}", redacted)
        return URL_USERINFO_RE.sub(rf"\1{REDACTED}@", redacted)

    def redact(self, value: Any, *, key: str | None = None) -> Any:
        if key is not None and SENSITIVE_KEY_RE.search(key):
            return REDACTED
        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, Mapping):
            return {
                item_key: self.redact(item_value, key=str(item_key))
                for item_key, item_value in value.items()
            }
        if isinstance(value, list):
            return [self.redact(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self.redact(item) for item in value)
        return value

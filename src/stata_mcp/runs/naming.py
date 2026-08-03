"""Unicode-safe descriptive names and time-sortable UUIDv7 run IDs."""

from __future__ import annotations

import re
import secrets
import threading
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

MAX_SLUG_LENGTH = 60
GENERIC_RUN_NAMES = frozenset(
    {
        "analysis",
        "do-file",
        "dofile",
        "run",
        "stata",
        "stata-run",
        "test",
        "untitled",
    }
)
RESERVED_FILENAMES = frozenset(
    {"con", "prn", "aux", "nul", "clock$"}
    | {f"com{number}" for number in range(1, 10)}
    | {f"lpt{number}" for number in range(1, 10)}
)
RUN_STEM_RE = re.compile(
    r"^(?P<timestamp>\d{4}-\d{2}-\d{2}_\d{6})__(?P<slug>.+)__(?P<display_id>[0-9a-f]{8})$"
)

_UUID7_LOCK = threading.Lock()
_UUID7_LAST_MILLISECONDS = -1
_UUID7_RANDOM = -1


@dataclass(frozen=True)
class RunIdentity:
    """Complete machine identity plus its human-readable filename stem."""

    run_id: UUID
    display_id: str
    run_name: str
    stem: str
    created_at: datetime


def _is_slug_character(character: str) -> bool:
    return unicodedata.category(character)[0] in {"L", "M", "N"}


def normalize_run_name(run_name: str) -> str:
    """Normalize a descriptive name to a bounded cross-platform Unicode slug."""
    if not isinstance(run_name, str):
        raise ValueError("run_name must be text")

    normalized = unicodedata.normalize("NFC", run_name).casefold()
    pieces: list[str] = []
    separator_pending = False
    for character in normalized:
        if _is_slug_character(character):
            if separator_pending and pieces:
                pieces.append("-")
            pieces.append(character)
            separator_pending = False
        else:
            separator_pending = True

    slug = unicodedata.normalize("NFC", "".join(pieces)).strip("-")
    slug = slug[:MAX_SLUG_LENGTH].rstrip("-")
    readable_characters = sum(character.isalnum() for character in slug)
    if readable_characters < 3:
        raise ValueError("run_name must contain at least three readable characters")
    if slug in GENERIC_RUN_NAMES:
        raise ValueError(
            "run_name must describe the task, for example descriptive-summary or cox-survival-model"
        )
    if slug in RESERVED_FILENAMES:
        raise ValueError("run_name resolves to an operating-system reserved filename")
    return slug


def _compose_uuid7(milliseconds: int, random_bits: int) -> UUID:
    if not 0 <= milliseconds < 2**48:
        raise ValueError("UUIDv7 timestamp is outside its 48-bit range")
    if not 0 <= random_bits < 2**74:
        raise ValueError("UUIDv7 random_bits must fit in 74 bits")
    random_a = random_bits >> 62
    random_b = random_bits & ((1 << 62) - 1)
    value = milliseconds << 80
    value |= 0x7 << 76
    value |= random_a << 64
    value |= 0b10 << 62
    value |= random_b
    return UUID(int=value)


def uuid7(*, now: datetime | None = None, random_bits: int | None = None) -> UUID:
    """Create an RFC 9562 UUIDv7, monotonic for IDs generated in this process."""
    timestamp = now or datetime.now().astimezone()
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("UUIDv7 time must be timezone-aware")
    milliseconds = int(timestamp.timestamp() * 1000)

    if random_bits is not None:
        return _compose_uuid7(milliseconds, random_bits)

    global _UUID7_LAST_MILLISECONDS, _UUID7_RANDOM
    with _UUID7_LOCK:
        if milliseconds > _UUID7_LAST_MILLISECONDS:
            _UUID7_LAST_MILLISECONDS = milliseconds
            _UUID7_RANDOM = secrets.randbits(74)
        else:
            _UUID7_RANDOM += 1
            if _UUID7_RANDOM >= 2**74:
                _UUID7_LAST_MILLISECONDS += 1
                _UUID7_RANDOM = 0
        return _compose_uuid7(_UUID7_LAST_MILLISECONDS, _UUID7_RANDOM)


def display_id(run_id: UUID) -> str:
    """Return the compact collision-resistant suffix shown in filenames."""
    return run_id.hex[-8:]


def create_run_stem(
    run_name: str, *, now: datetime | None = None, run_id: UUID | None = None
) -> str:
    """Create the identical stem used by a run folder, do-file, and logs."""
    created_at = now or datetime.now().astimezone()
    if created_at.tzinfo is None or created_at.utcoffset() is None:
        raise ValueError("run timestamp must be timezone-aware")
    identifier = run_id or uuid7(now=created_at)
    if identifier.version != 7:
        raise ValueError("run_id must be UUIDv7")
    slug = normalize_run_name(run_name)
    return f"{created_at:%Y-%m-%d_%H%M%S}__{slug}__{display_id(identifier)}"


def slug_from_stem(stem: str) -> str | None:
    """Extract a validated descriptive slug from a canonical run stem."""
    match = RUN_STEM_RE.fullmatch(stem)
    if match is None:
        return None
    slug = match.group("slug")
    try:
        return slug if normalize_run_name(slug) == slug else None
    except ValueError:
        return None


def create_run_identity(run_name: str, *, now: datetime | None = None) -> RunIdentity:
    """Create one internally consistent full ID, display ID, slug, and stem."""
    created_at = now or datetime.now().astimezone()
    identifier = uuid7(now=created_at)
    slug = normalize_run_name(run_name)
    return RunIdentity(
        run_id=identifier,
        display_id=display_id(identifier),
        run_name=slug,
        stem=create_run_stem(slug, now=created_at, run_id=identifier),
        created_at=created_at,
    )

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from stata_mcp.runs import naming
from stata_mcp.runs.naming import (
    create_run_identity,
    create_run_stem,
    display_id,
    normalize_run_name,
    slug_from_stem,
    uuid7,
)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Diabetes Survival Model", "diabetes-survival-model"),
        ("Cox___model / adjusted", "cox-model-adjusted"),
        ("  blood-pressure summary  ", "blood-pressure-summary"),
        ("การรอดชีพ ผู้ป่วยเบาหวาน", "การรอดชีพ-ผู้ป่วยเบาหวาน"),
        ("Café outcomes", "café-outcomes"),
    ],
)
def test_descriptive_names_normalize_readably(name: str, expected: str) -> None:
    assert normalize_run_name(name) == expected


@pytest.mark.unit
@pytest.mark.parametrize(
    "name",
    ["analysis", "do-file", "dofile", "run", "stata", "test", "untitled", "CON", "nul"],
)
def test_generic_and_reserved_names_are_rejected(name: str) -> None:
    with pytest.raises(ValueError, match=r"describe|reserved"):
        normalize_run_name(name)


@pytest.mark.unit
@pytest.mark.parametrize("name", ["", " ", "--", "a", "💉💉💉"])
def test_names_without_three_readable_characters_are_rejected(name: str) -> None:
    with pytest.raises(ValueError, match="three readable"):
        normalize_run_name(name)


@pytest.mark.unit
def test_non_text_name_is_rejected() -> None:
    with pytest.raises(ValueError, match="must be text"):
        normalize_run_name(123)  # type: ignore[arg-type]


@pytest.mark.unit
def test_stem_preserves_timestamp_slug_and_uuid_display_id() -> None:
    now = datetime(2026, 8, 3, 14, 30, 45, tzinfo=UTC)
    run_id = uuid7(now=now, random_bits=0x123456789ABCDEF)

    stem = create_run_stem("Adjusted Cox Survival", now=now, run_id=run_id)

    assert stem == f"2026-08-03_143045__adjusted-cox-survival__{display_id(run_id)}"
    assert slug_from_stem(stem) == "adjusted-cox-survival"
    assert slug_from_stem("not-a-run-stem") is None


@pytest.mark.unit
def test_uuid7_embeds_millisecond_time_and_sorts() -> None:
    first_time = datetime(2026, 8, 3, 14, 30, tzinfo=UTC)
    second_time = first_time + timedelta(milliseconds=1)
    first = uuid7(now=first_time, random_bits=1)
    second = uuid7(now=second_time, random_bits=0)

    assert first.version == 7
    assert first.variant == "specified in RFC 4122"
    assert first.int < second.int
    assert first.int >> 80 == int(first_time.timestamp() * 1000)
    assert re.fullmatch(r"[0-9a-f]{8}", display_id(first))


@pytest.mark.unit
def test_uuid7_default_generation_is_monotonic() -> None:
    first = uuid7()
    second = uuid7()

    assert first.version == second.version == 7
    assert first.int < second.int


@pytest.mark.unit
@pytest.mark.parametrize("random_bits", [-1, 2**74])
def test_uuid7_rejects_random_values_outside_74_bits(random_bits: int) -> None:
    with pytest.raises(ValueError, match="74 bits"):
        uuid7(now=datetime(2026, 8, 3, tzinfo=UTC), random_bits=random_bits)


@pytest.mark.unit
def test_uuid7_rejects_naive_time() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        uuid7(now=datetime(2026, 8, 3))


@pytest.mark.unit
def test_uuid7_rejects_time_before_unix_epoch() -> None:
    with pytest.raises(ValueError, match="48-bit range"):
        uuid7(now=datetime(1, 1, 1, tzinfo=UTC), random_bits=0)


@pytest.mark.unit
def test_uuid7_monotonic_counter_rolls_to_next_millisecond(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    timestamp = datetime(2026, 8, 3, tzinfo=UTC)
    milliseconds = int(timestamp.timestamp() * 1000)
    monkeypatch.setattr(naming, "_UUID7_LAST_MILLISECONDS", milliseconds)
    monkeypatch.setattr(naming, "_UUID7_RANDOM", 2**74 - 1)

    identifier = uuid7(now=timestamp)

    assert identifier.int >> 80 == milliseconds + 1


@pytest.mark.unit
@given(st.text(min_size=1, max_size=200))
def test_normalized_names_are_safe_idempotent_and_bounded(name: str) -> None:
    try:
        slug = normalize_run_name(name)
    except ValueError:
        return

    assert normalize_run_name(slug) == slug
    assert 3 <= len(slug) <= 60
    assert not slug.startswith("-")
    assert not slug.endswith("-")
    assert "--" not in slug
    assert all(
        character == "-" or unicodedata.category(character)[0] in {"L", "M", "N"}
        for character in slug
    )


@pytest.mark.unit
@given(
    st.lists(
        st.sampled_from(["study", "model", "outcome", "cohort"]),
        min_size=2,
        max_size=8,
    ),
    st.sampled_from([" ", "_", "/", "::", "---", " . "]),
)
def test_separator_variants_collapse_to_single_hyphens(words: list[str], separator: str) -> None:
    assert normalize_run_name(separator.join(words)) == normalize_run_name("-".join(words))


@pytest.mark.unit
@given(st.text(alphabet=st.characters(whitelist_categories=("L", "N")), min_size=61, max_size=150))
def test_long_names_never_exceed_filename_limit(name: str) -> None:
    slug = normalize_run_name(name)
    assert len(slug) <= 60


@pytest.mark.unit
@given(
    st.sampled_from(["con", "prn", "aux", "nul", "com1", "com9", "lpt1", "lpt9"]),
    st.sampled_from([str.lower, str.upper, str.title]),
)
def test_reserved_filename_case_variants_are_always_rejected(
    reserved: str,
    transform: Callable[[str], str],
) -> None:
    with pytest.raises(ValueError, match="reserved"):
        normalize_run_name(transform(reserved))


@pytest.mark.unit
def test_stem_rejects_naive_time_and_non_uuid7() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        create_run_stem("descriptive model", now=datetime(2026, 8, 3))
    with pytest.raises(ValueError, match="UUIDv7"):
        create_run_stem(
            "descriptive model",
            now=datetime(2026, 8, 3, tzinfo=UTC),
            run_id=uuid4(),
        )


@pytest.mark.unit
def test_slug_parser_rejects_reserved_slug_and_identity_is_consistent() -> None:
    assert slug_from_stem("2026-08-03_143045__con__12345678") is None

    identity = create_run_identity(
        "Primary outcome model",
        now=datetime(2026, 8, 3, 14, 30, 45, tzinfo=UTC),
    )
    assert identity.run_name == "primary-outcome-model"
    assert identity.display_id == display_id(identity.run_id)
    assert identity.stem.endswith(identity.display_id)

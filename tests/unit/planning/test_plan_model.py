from __future__ import annotations

import pytest
from pydantic import ValidationError

from stata_mcp.planning.model import DatasetProfile


@pytest.mark.unit
def test_dataset_profile_is_aggregate_only() -> None:
    profile = DatasetProfile(
        dataset="cohort.dta",
        observations=100,
        variables=12,
        variable_names=("outcome", "exposure"),
        missing_counts={"outcome": 2},
    )
    assert profile.observations == 100

    with pytest.raises(ValidationError):
        DatasetProfile.model_validate(
            {
                "dataset": "cohort.dta",
                "observations": 100,
                "variables": 12,
                "variable_names": ["outcome"],
                "missing_counts": {},
                "rows": [{"patient_id": "secret"}],
            }
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    "changes",
    [
        {"variable_names": ("outcome", "outcome")},
        {"missing_counts": {"unknown": 1}},
        {"missing_counts": {"outcome": 101}},
    ],
)
def test_dataset_profile_rejects_inconsistent_aggregates(changes: dict[str, object]) -> None:
    payload = {
        "dataset": "cohort.dta",
        "observations": 100,
        "variables": 12,
        "variable_names": ("outcome", "exposure"),
        "missing_counts": {"outcome": 2},
        **changes,
    }
    with pytest.raises(ValidationError):
        DatasetProfile.model_validate(payload)

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

from stata_mcp.execution.base import ExecutionRequest
from stata_mcp.execution.batch import BatchBackend
from stata_mcp.execution.controller import ExecutionController
from stata_mcp.runs.artifacts import prepare_run_artifacts
from stata_mcp.runs.model import RunRecord
from stata_mcp.runs.naming import create_run_stem, uuid7
from stata_mcp.runs.store import RunStore
from stata_mcp.security.redaction import SecretRedactor

FAKE_STATA = Path(__file__).parents[1] / "fixtures" / "fake_stata.py"


@pytest.mark.security
def test_configured_secrets_and_common_credentials_are_redacted() -> None:
    redactor = SecretRedactor(
        secrets=("super-secret-token-123", "database-password-456"),
    )
    source = (
        "Authorization: Bearer abc.def.ghi\n"
        "API_KEY=sk-test-abcdefghijklmnopqrstuvwxyz\n"
        "url=https://user:password@example.org/data\n"
        "configured=super-secret-token-123 database-password-456\n"
    )

    redacted = redactor.redact_text(source)

    assert "super-secret" not in redacted
    assert "database-password" not in redacted
    assert "abc.def.ghi" not in redacted
    assert "sk-test" not in redacted
    assert "user:password" not in redacted
    assert redacted.count("[REDACTED]") >= 5


@pytest.mark.security
def test_nested_error_data_is_redacted_without_changing_nonsecret_values() -> None:
    redactor = SecretRedactor(secrets=("token-value-999",))
    payload = {
        "message": "failed with token-value-999",
        "nested": ["ordinary", {"password": "patient-db-pass"}],
        "count": 4,
    }
    assert redactor.redact(payload) == {
        "message": "failed with [REDACTED]",
        "nested": ["ordinary", {"password": "[REDACTED]"}],
        "count": 4,
    }


@pytest.mark.security
def test_execution_redacts_configured_secret_before_log_is_finalized(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "execution-secret-token-12345"
    monkeypatch.setenv("RESEARCH_API_TOKEN", secret)
    now = datetime.now(UTC)
    run_id = uuid7(now=now, random_bits=76)
    name = "secret-redaction-check"
    record = RunRecord(
        run_id=run_id,
        project_id=UUID("018f7284-7bed-7f37-a9a6-91fdca3b78c2"),
        run_name=name,
        stem=create_run_stem(name, now=now, run_id=run_id),
        actor_type="agent",
        actor_client="security-test",
        working_directory=tmp_path,
        created_at=now,
    )
    store = RunStore(tmp_path)
    store.create(record)
    artifacts = prepare_run_artifacts(tmp_path, record, f"* FAKE:LOG_SECRET={secret}\n")

    ExecutionController(store, BatchBackend(), artifact_root=tmp_path).execute(
        run_id,
        ExecutionRequest(
            command=(sys.executable, str(FAKE_STATA)),
            dofile=artifacts.dofile,
            working_directory=artifacts.run_directory,
            log_path=artifacts.log,
            smcl_path=artifacts.smcl,
            timeout_seconds=2,
        ),
    )

    finalized = artifacts.log.read_text(encoding="utf-8")
    assert secret not in finalized
    assert "token=[REDACTED]" in finalized

from __future__ import annotations

import pytest

from stata_mcp import central_launcher


@pytest.mark.unit
def test_central_launcher_warns_and_delegates(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    called = False

    def fake_main() -> None:
        nonlocal called
        called = True

    monkeypatch.setattr("stata_mcp.cli.main", fake_main)

    central_launcher.main()

    assert called is True
    assert "deprecated" in capsys.readouterr().err

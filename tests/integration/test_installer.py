from __future__ import annotations

import json
import shutil
import tomllib
from pathlib import Path

import pytest

from stata_mcp.install.clients import ClientSpec
from stata_mcp.install.discovery import discover_stata
from stata_mcp.install.doctor import run_install_doctor
from stata_mcp.install.manager import InstallManager

FIXTURES = Path(__file__).parents[1] / "fixtures" / "client-configs"
REPOSITORY = Path(__file__).parents[2]


@pytest.mark.integration
def test_repeat_install_is_idempotent_and_installs_both_skills(tmp_path: Path) -> None:
    config = tmp_path / "claude.json"
    shutil.copy2(FIXTURES / "claude.json", config)
    spec = ClientSpec(
        name="claude",
        config_path=config,
        config_format="json",
        server_key_path=("mcpServers",),
        skills_root=tmp_path / "claude-skills",
    )
    manager = InstallManager(
        clients=(spec,),
        state_root=tmp_path / "installer-state",
        skills_source=REPOSITORY / "skills",
        server_command=("python-test", "-m", "stata_mcp.cli", "server"),
        stata_cli=Path("/opt/stata/stata-mp"),
    )

    first = manager.install_all()
    installed_bytes = config.read_bytes()
    second = manager.install_all()

    assert first.changed is True
    assert second.changed is False
    assert config.read_bytes() == installed_bytes
    assert len(first.backup_paths) == 1
    assert first.backup_paths[0].read_bytes() == (FIXTURES / "claude.json").read_bytes()
    assert second.backup_paths == ()
    assert sorted(path.name for path in spec.skills_root.iterdir()) == [
        "stata-analyst",
        "stata-planner",
    ]
    assert (spec.skills_root / "stata-planner" / "SKILL.md").is_file()
    assert (spec.skills_root / "stata-analyst" / "SKILL.md").is_file()


@pytest.mark.integration
def test_rollback_restores_exact_config_and_removes_only_installed_skills(
    tmp_path: Path,
) -> None:
    config = tmp_path / "claude.json"
    shutil.copy2(FIXTURES / "claude.json", config)
    original = config.read_bytes()
    project_artifact = tmp_path / "research" / "analysis" / "stata" / "RUNS.md"
    project_artifact.parent.mkdir(parents=True)
    project_artifact.write_text("# Existing research runs\n", encoding="utf-8")
    spec = ClientSpec(
        name="claude",
        config_path=config,
        config_format="json",
        server_key_path=("mcpServers",),
        skills_root=tmp_path / "claude-skills",
    )
    manager = InstallManager(
        clients=(spec,),
        state_root=tmp_path / "installer-state",
        skills_source=REPOSITORY / "skills",
        server_command=("python-test", "-m", "stata_mcp.cli", "server"),
        stata_cli=None,
    )

    manager.install_all()
    rolled_back = manager.rollback()

    assert rolled_back.changed is True
    assert config.read_bytes() == original
    assert not (spec.skills_root / "stata-planner").exists()
    assert not (spec.skills_root / "stata-analyst").exists()
    assert project_artifact.read_text(encoding="utf-8") == "# Existing research runs\n"


@pytest.mark.integration
def test_uninstall_removes_only_owned_client_entries_and_preserves_project_data(
    tmp_path: Path,
) -> None:
    config = tmp_path / "claude.json"
    shutil.copy2(FIXTURES / "claude.json", config)
    project_data = tmp_path / "project" / "data" / "cohort.dta"
    project_data.parent.mkdir(parents=True)
    project_data.write_bytes(b"proprietary-project-data")
    spec = ClientSpec(
        name="claude",
        config_path=config,
        config_format="json",
        server_key_path=("mcpServers",),
        skills_root=tmp_path / "claude-skills",
    )
    manager = InstallManager(
        clients=(spec,),
        state_root=tmp_path / "installer-state",
        skills_source=REPOSITORY / "skills",
        server_command=("python-test", "-m", "stata_mcp.cli", "server"),
        stata_cli=None,
    )

    manager.install_all()
    uninstalled = manager.uninstall()

    config_text = config.read_text(encoding="utf-8")
    assert uninstalled.changed is True
    assert '"stata-mcp"' not in config_text
    assert '"existing-server"' in config_text
    assert '"theme": "system"' in config_text
    assert not (spec.skills_root / "stata-planner").exists()
    assert not (spec.skills_root / "stata-analyst").exists()
    assert project_data.read_bytes() == b"proprietary-project-data"


@pytest.mark.integration
def test_repair_restores_drifted_owned_config_and_skills(tmp_path: Path) -> None:
    config = tmp_path / "claude.json"
    shutil.copy2(FIXTURES / "claude.json", config)
    spec = ClientSpec(
        name="claude",
        config_path=config,
        config_format="json",
        server_key_path=("mcpServers",),
        skills_root=tmp_path / "claude-skills",
    )
    manager = InstallManager(
        clients=(spec,),
        state_root=tmp_path / "installer-state",
        skills_source=REPOSITORY / "skills",
        server_command=("python-test", "-m", "stata_mcp.cli", "server"),
        stata_cli=None,
    )
    manager.install_all()
    payload = json.loads(config.read_text(encoding="utf-8"))
    payload["mcpServers"]["stata-mcp"]["command"] = "broken-command"
    config.write_text(json.dumps(payload), encoding="utf-8")
    planner = spec.skills_root / "stata-planner" / "SKILL.md"
    planner.write_text("broken skill\n", encoding="utf-8")

    repaired = manager.repair()

    fixed = json.loads(config.read_text(encoding="utf-8"))
    assert repaired.changed is True
    assert repaired.backup_paths
    assert fixed["mcpServers"]["stata-mcp"]["command"] == "python-test"
    assert planner.read_bytes() == (REPOSITORY / "skills/stata-planner/SKILL.md").read_bytes()


@pytest.mark.integration
def test_codex_toml_install_preserves_unrelated_configuration(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    shutil.copy2(FIXTURES / "codex.toml", config)
    spec = ClientSpec(
        name="codex",
        config_path=config,
        config_format="toml",
        server_key_path=("mcp_servers",),
        skills_root=tmp_path / "codex-skills",
    )
    manager = InstallManager(
        clients=(spec,),
        state_root=tmp_path / "installer-state",
        skills_source=REPOSITORY / "skills",
        server_command=("python-test", "-m", "stata_mcp.cli", "server"),
        stata_cli=Path("/Applications/Stata/StataMP"),
    )

    first = manager.install_all()
    installed = config.read_text(encoding="utf-8")
    second = manager.install_all()

    assert first.changed is True
    assert second.changed is False
    assert 'model = "gpt-5"' in installed
    assert "[mcp_servers.existing-server]" in installed
    assert "[mcp_servers.stata-mcp]" in installed
    parsed = tomllib.loads(installed)
    assert parsed["mcp_servers"]["stata-mcp"]["env"]["STATA_CLI"] == str(
        Path("/Applications/Stata/StataMP")
    )
    assert config.read_text(encoding="utf-8") == installed


@pytest.mark.integration
def test_selected_codex_install_replaces_old_skill_and_rolls_back_exactly(
    tmp_path: Path,
) -> None:
    codex_config = tmp_path / "codex.toml"
    codex_config.write_text(
        '[mcp_servers.stata-mcp]\ncommand = "stata-mcp-central"\n', encoding="utf-8"
    )
    untouched_config = tmp_path / "claude.json"
    untouched_config.write_text('{"mcpServers": {}}\n', encoding="utf-8")
    old_planner = tmp_path / "codex-skills/stata-planner"
    old_planner.mkdir(parents=True)
    (old_planner / "SKILL.md").write_text("old planner\n", encoding="utf-8")
    original_config = codex_config.read_bytes()
    specs = (
        ClientSpec("codex", codex_config, "toml", ("mcp_servers",), tmp_path / "codex-skills"),
        ClientSpec(
            "claude-code",
            untouched_config,
            "json",
            ("mcpServers",),
            tmp_path / "claude-skills",
        ),
    )
    manager = InstallManager(
        clients=specs,
        state_root=tmp_path / "state",
        skills_source=REPOSITORY / "skills",
        server_command=("new-python", "-m", "stata_mcp.cli", "server"),
        stata_cli=None,
    )

    installed = manager.install_selected("codex")

    assert installed.changed is True
    assert 'command = "new-python"' in codex_config.read_text(encoding="utf-8")
    assert untouched_config.read_text(encoding="utf-8") == '{"mcpServers": {}}\n'
    assert not (tmp_path / "claude-skills").exists()
    assert (old_planner / "SKILL.md").read_bytes() == (
        REPOSITORY / "skills/stata-planner/SKILL.md"
    ).read_bytes()
    assert (tmp_path / "codex-skills/stata-analyst/SKILL.md").is_file()

    rolled_back = manager.rollback()

    assert rolled_back.changed is True
    assert codex_config.read_bytes() == original_config
    assert (old_planner / "SKILL.md").read_text(encoding="utf-8") == "old planner\n"
    assert not (tmp_path / "codex-skills/stata-analyst").exists()


@pytest.mark.integration
def test_doctor_reports_installed_server_skills_and_discovered_stata(tmp_path: Path) -> None:
    stata = tmp_path / "stata-mp"
    stata.write_text("#!/bin/sh\n", encoding="utf-8")
    stata.chmod(0o755)
    config = tmp_path / "client.json"
    spec = ClientSpec(
        name="test-client",
        config_path=config,
        config_format="json",
        server_key_path=("mcpServers",),
        skills_root=tmp_path / "skills",
    )
    manager = InstallManager(
        clients=(spec,),
        state_root=tmp_path / "state",
        skills_source=REPOSITORY / "skills",
        server_command=("python-test", "-m", "stata_mcp.cli", "server"),
        stata_cli=stata,
    )
    manager.install_all()

    discovered = discover_stata(environ={"STATA_CLI": str(stata)})
    report = run_install_doctor((spec,), REPOSITORY / "skills", discovered)

    assert discovered == stata.resolve()
    assert report.healthy is True
    assert all(check.ok for check in report.checks)


@pytest.mark.integration
def test_failed_multi_client_install_leaves_every_client_unchanged(tmp_path: Path) -> None:
    good = tmp_path / "good.json"
    shutil.copy2(FIXTURES / "claude.json", good)
    original = good.read_bytes()
    bad = tmp_path / "bad.json"
    bad.write_text("{invalid", encoding="utf-8")
    specs = (
        ClientSpec("good", good, "json", ("mcpServers",), tmp_path / "good-skills"),
        ClientSpec("bad", bad, "json", ("mcpServers",), tmp_path / "bad-skills"),
    )
    manager = InstallManager(
        clients=specs,
        state_root=tmp_path / "state",
        skills_source=REPOSITORY / "skills",
        server_command=("python-test", "-m", "stata_mcp.cli", "server"),
        stata_cli=None,
    )

    with pytest.raises(ValueError, match="invalid client configuration"):
        manager.install_all()

    assert good.read_bytes() == original
    assert not specs[0].skills_root.exists()

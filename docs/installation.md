# Installation

## Prerequisites

- Python 3.11–3.13 and [uv](https://docs.astral.sh/uv/).
- A separately installed and licensed Stata 17 or newer.
- Codex, Claude Code, Claude Desktop (macOS/Windows), Gemini CLI, or Cursor.

Until the first package release, install the reviewed source checkout:

```console
git clone https://github.com/taewat07/STATA-MCP-AGENT.git
cd STATA-MCP-AGENT
uv tool install .
```

Install one stdio server entry and both canonical skills:

```console
stata-mcp install --all
```

Discovery checks `STATA_CLI`, executable search path, and standard macOS, Windows, or Linux locations. The installer uses the active Python interpreter and installs `stata-planner` plus `stata-analyst` into supported user skill directories. No username or research workspace is hardcoded.

## Safety lifecycle

Existing client configuration is backed up before atomic modification. Repeating installation performs no write when owned configuration and skills match.

```console
stata-mcp doctor
stata-mcp repair --all
stata-mcp upgrade --all
stata-mcp rollback --all
stata-mcp uninstall --all
```

`doctor` is read-only. `repair` restores owned entries. `upgrade` performs transactional reconciliation. `rollback` restores exact pre-install configuration. `uninstall` removes only owned entries and unchanged skill copies. None inspects, moves, deletes, or rewrites project data or run artifacts. Restart the client after lifecycle changes.

After `stata-mcp uninstall --all`, remove the Python command itself with:

```console
uv tool uninstall stata-mcp-repro
```

## Initialize a research project

Installation creates no workspace. From the original project:

```console
cd "/path/to/research-project"
stata-mcp project status
stata-mcp project init --artifact-dir "analysis/stata" --name "Readable study name"
stata-mcp project status
```

Initialization fails safely when `.stata-mcp.toml` exists. Artifact paths must be relative and remain inside the project.

## Verify from an agent

After restarting the client, ask the agent to call `project_status`. It must report the selected project and artifact root. Ask it to use `stata-planner` for a material analysis; the planner must inspect metadata before questions and cannot execute. After explicit plan approval, `stata-analyst` prepares and runs a descriptively named analysis. Confirm the same run appears in `<artifact_dir>/RUNS.md` and the dashboard.

If discovery fails, run `stata-mcp doctor`, then `stata-mcp repair --all`. Repair the one managed installation instead of pasting guessed executable paths into every client.

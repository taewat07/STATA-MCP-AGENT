# Installation

Install the MCP server and both canonical Stata agent skills together:

```bash
stata-mcp install --all
```

The installer discovers Stata from `STATA_CLI`, the executable search path, and standard macOS, Windows, or Linux locations. It writes one stdio server entry using the active Python interpreter and installs `stata-planner` plus `stata-analyst` into each supported client's user skill directory.

Supported managed clients are Codex, Claude Code, Claude Desktop on supported desktop platforms, Gemini CLI, and Cursor. Every path derives from the current user's home directory; no username and no project workspace path is hardcoded.

## Safety lifecycle

Every existing client configuration is copied to the installer state directory before modification. Writes use same-directory atomic replacement. Repeating install performs no write when configuration and skills already match.

```bash
stata-mcp doctor
stata-mcp repair --all
stata-mcp upgrade --all
stata-mcp rollback --all
stata-mcp uninstall --all
```

`doctor` is read-only. `repair` restores drifted owned entries. `upgrade` applies the same transactional reconciliation with the installed version. `rollback` restores the exact pre-install configuration. `uninstall` removes only the owned `stata-mcp` entry and unchanged installed skill copies.

These commands never inspect, move, delete, or rewrite Stata projects, datasets, do-files, logs, runs, or the former central archive.

Restart the AI client after installation, repair, upgrade, rollback, or uninstall so it reloads MCP and skill configuration.

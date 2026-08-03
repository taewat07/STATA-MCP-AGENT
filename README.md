# STATA-MCP Repro

STATA-MCP Repro is an open-source Stata execution platform for humans and AI agents. Every managed analysis belongs to its original project and produces immutable, human-readable `.do`, `.log`, `.smcl`, result, graph, and provenance artifacts.

This project is under active development. The current implementation is derived from SepineTam's MCP-for-Stata 1.21.3 and is not affiliated with or endorsed by StataCorp LLC.

## Product invariants

- No forced `stata-mcp-folder`.
- No duplicated central artifact workspace.
- Project-local paths are explicit and validated.
- Completed runs are immutable.
- Humans and agents use the same run model.
- Managed analyses require a reviewed plan.
- Security and provenance are enforced by the server, not by prompt text.

See the repository implementation plan and tracker in the parent project directory during initial development.


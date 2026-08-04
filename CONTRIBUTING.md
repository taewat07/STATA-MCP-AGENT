# Contributing

Contributions must preserve project-local storage, immutable provenance, safe defaults, and identical human/agent run semantics.

## Development contract

1. Fork and branch from `main`.
2. Install locked dependencies with `uv sync --locked --group dev`.
3. Add a failing test that proves the defect or contract change.
4. Implement the smallest root fix. Never weaken path, planning, or provenance checks to make a test pass.
5. Run:

   ```console
   uv run ruff format --check .
   uv run ruff check .
   uv run mypy src
   uv run pytest -m "not stata" --cov=stata_mcp
   uv run mkdocs build --strict
   uv run python scripts/check_docs_links.py
   ```

6. Describe user impact, tests, security implications, and licensed-Stata evidence in the pull request. Use synthetic data only.

Stata-dependent tests use the `stata` marker and run only where a valid private license exists. Never commit licenses, datasets, patient rows, real logs, credentials, or generated research artifacts.

## Architecture changes and RFCs

Open an RFC issue before changing a public MCP schema, storage layout, run lifecycle, security boundary, planning gate, installation target, or supported platform. State the problem, constraints, one recommended design, migration, security analysis, rejected designs, and acceptance tests. Maintainers record accepted decisions under `docs/adr/`. Implementation starts only after acceptance; emergency security repairs may land first and document the decision before disclosure.

## Upstream synchronization

Upstream code is evidence, not an automatic merge source. Record repository URL, immutable commit, license, files examined, and local tests. Fetch into a temporary branch; compare behavior and provenance contracts; port focused changes with attribution; run security, MCP contract, migration, and fake-backend suites. Never merge an upstream tree wholesale. Update `THIRD_PARTY_NOTICES.md` when code or assets are incorporated. A maintainer reviews license compatibility and signs off before merge.

## Release and compatibility policy

The project uses Semantic Versioning. Public MCP tools, HTTP schemas, manifest fields, CLI commands, artifact layouts, error codes, and documented Python interfaces form the compatibility surface. Breaking changes require a major release after `1.0.0`. During `0.x`, a minor version may break only when migration and release notes are supplied.

Deprecation lasts two consecutive minor releases: release N announces the replacement and emits machine-readable metadata; N+1 retains both paths and warns; N+2 may remove the old path. Security fixes may disable an unsafe path immediately, with migration guidance.

## Reports

Use GitHub issues for reproducible bugs and feature RFCs. Follow [SECURITY.md](SECURITY.md) for vulnerabilities. Participation requires [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

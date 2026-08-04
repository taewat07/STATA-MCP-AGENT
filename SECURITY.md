# Security Policy

STATA-MCP Repro executes local Stata code and can read research datasets. Treat its MCP tools as a privileged local capability. The default safe profile minimizes that capability, but it does not make untrusted Stata code safe to run outside the enforced managed-run interface.

## Supported versions

| Version | Security support |
|---|---|
| 0.1.x | Supported during pre-release development |
| Earlier or unversioned copies | Unsupported |

Security fixes are released on the latest supported patch version. Upgrade before reporting a vulnerability that is already fixed there.

## Report a vulnerability

Use the repository's private [GitHub security advisory form](https://github.com/t-hansrivijit/stata-mcp-repro/security/advisories/new). Do not disclose exploitable details, credentials, patient data, licensed Stata files, or private datasets in a public issue.

Include:

- affected version and operating system;
- MCP client and transport;
- minimal reproduction using synthetic data;
- expected and observed security boundary;
- impact and any known workaround.

Remove secrets and personal data from logs before attaching them. Maintainers acknowledge private reports within three business days. Critical findings target a fix or containment within seven days; other validated findings target 30 days. Disclosure follows validation, regression testing, reporter review when practical, and a supported release. These are response targets, not guarantees from unpaid maintainers.

## Default security boundary

The supported default is a local stdio MCP server operating inside an explicitly initialized project. The server:

- resolves canonical paths and rejects traversal, control characters, unsupported cross-platform path syntax, and symlink escapes;
- permits project reads, artifact reads, run reads, and run-owned writes only through explicit path capabilities;
- writes generated outputs through `$STATA_MCP_RUN_OUTPUTS` and reads project files through `$STATA_MCP_PROJECT_ROOT`;
- blocks shell escapes, embedded runtimes, external do-file execution, unmanaged file commands, destructive file commands, working-directory changes, and package-management commands in ordinary runs;
- requires project policy plus explicit user approval for privileged operations;
- redacts configured secrets and common credential forms before logs and public errors are finalized;
- starts Stata in an isolated process group and terminates descendants on cancellation or timeout;
- records immutable run provenance under the project-selected artifact directory.

Package installation is not exposed through the ordinary MCP tool surface. A human invoking the separate CLI boundary must name and explicitly confirm the third-party package and source. Installed Stata packages execute with the user's local permissions and must be reviewed independently.

## Trust model

The project root, initialized manifest, local Stata installation, operating-system account, and MCP client configuration are trusted. Dataset contents, requested Stata code, run names, file names, tool arguments, logs, and third-party packages are untrusted inputs.

The server does not upload datasets or artifacts. The supported dashboard binds exclusively to `127.0.0.1`, authenticates every API request with a short-lived in-memory bearer token, and emits no-store and browser-hardening headers. VS Code connects to that existing service and cannot launch the MCP server.

## Important limitations

- Stata itself is proprietary software and is not bundled, licensed, or sandboxed by this project.
- The command policy is defense in depth, not an operating-system sandbox. Run the MCP server under an account with only the filesystem permissions the analysis needs.
- Anyone who can edit the project manifest or replace the local Stata executable crosses the trust boundary.
- Secret redaction reduces accidental disclosure; it cannot identify every possible sensitive value. Never place credentials or patient-level data in do-files, run names, plan notes, or prompts.
- Statistical approval confirms a reviewed analysis plan. It does not establish clinical validity, regulatory compliance, or patient-care authority.

## Security testing

Pull requests run adversarial path, command, injection, redaction, cancellation, dependency-audit, secret-scan, and SBOM checks. Reproduce local security tests with:

```console
uv sync --locked --group dev
uv run pytest -m security -v
uvx pip-audit
```

The full asset, trust-boundary, privileged-operation, and residual-risk analysis is in [docs/security.md](docs/security.md).

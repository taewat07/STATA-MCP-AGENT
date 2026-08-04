# Governance and releases

## Versioning and deprecation

Semantic Versioning covers MCP/HTTP schemas, CLI commands, manifest and artifact formats, error codes, and documented interfaces. Before 1.0, breaking minor releases require migration guidance. After 1.0, breaking changes require a major release.

Deprecations last two minor releases. Release N announces replacement and machine-readable metadata; N+1 retains old and new behavior with warnings; N+2 may remove old behavior. An exploitable path may be disabled immediately.

## RFCs and decisions

Changes to architecture, compatibility, security, storage, lifecycle, planning, or platform support require an RFC issue with evidence, one recommended design, migration, security analysis, and acceptance tests. Accepted decisions are recorded as architecture decision records. See the [contribution contract](https://github.com/t-hansrivijit/stata-mcp-repro/blob/main/CONTRIBUTING.md).

## Upstream synchronization

Record upstream URL, immutable commit, license, files, and tests. Inspect on a temporary branch, port only focused behavior, preserve attribution, update notices, and run full security and contract suites. No wholesale upstream merge enters `main`.

## Vulnerability response

Maintainers acknowledge private reports within three business days, triage severity and affected versions, reproduce with synthetic data, prepare a private fix and regression test, request reporter validation when possible, then coordinate release and advisory. Critical issues target a fix or containment within seven days; lower severity issues target 30 days. Patient data and exploit details stay private. Support timelines are targets, not guarantees from unpaid maintainers.

## Release authority

A maintainer releases only from protected `main` after no-Stata CI, available licensed-Stata evidence, documentation, installed-wheel contracts, SBOM, checksums, signatures, and benchmark gates pass. Compatibility claims require recorded evidence.

Tag publication uses GitHub OIDC for keyless Sigstore bundles and TestPyPI trusted publishing; long-lived publishing tokens are not accepted. Repository owners must register the `release` GitHub environment as a TestPyPI trusted publisher before the first `v*` tag. The workflow installs the published version from TestPyPI and repeats the MCP handshake before attaching release assets.

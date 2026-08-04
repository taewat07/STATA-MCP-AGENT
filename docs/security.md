# Security and threat model

## Protected assets

Research datasets, patient confidentiality, credentials, project source, Stata license material, run integrity, and host filesystem are protected. Trusted components are the operating-system account, chosen project root, validated manifest, installed package, configured client, and local Stata executable. Tool inputs, Stata code, paths, names, datasets, logs, browser requests, imported archives, and third-party packages are untrusted.

## Enforced controls

- canonical capability paths reject traversal, Unicode ambiguity, control characters, foreign drive syntax, and symlink escapes;
- safe command policy rejects shell/embedded runtimes, destructive commands, directory changes, external do-files, unmanaged writes, and package management;
- preparation validates before creating run artifacts;
- subprocess groups are terminated on timeout and cancellation;
- secrets are redacted before final logs and public errors;
- run finalization is lock-protected, atomic, hashed, and immutable;
- dashboard accepts authenticated `/api/*` requests only, binds exactly to `127.0.0.1`, stores tokens in memory, expires them, disables caching, framing, and MIME sniffing;
- artifact and graph reads are bounded and remain inside an owning run.

## Privileged operations

Ordinary MCP execution cannot install packages or use a shell. Third-party ado installation is a separate human CLI boundary requiring an explicit package, source, and confirmation. Treat package code as native code under the user's permissions. Project initialization and reviewed migration are explicit human actions. The product does not bypass operating-system access controls.

## Residual risk

Stata is proprietary and not sandboxed. Command filtering is defense in depth, not an OS sandbox. A malicious local process with the user's permissions, a replaced Stata binary, an edited manifest, or a compromised AI client crosses the trust boundary. Redaction cannot infer every sensitive value. Statistical plan approval does not establish clinical correctness, regulatory compliance, or care authority.

Use a least-privilege OS account, encrypted storage, synthetic test data, reviewed dependencies, and institutional controls appropriate to the dataset. Never place credentials or patient rows in prompts, run names, plan notes, issues, or pull requests.

Vulnerability reporting and response commitments are in the repository [security policy](https://github.com/t-hansrivijit/stata-mcp-repro/blob/main/SECURITY.md).

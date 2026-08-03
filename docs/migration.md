# Migrating a legacy central workspace

Migration is copy-first and project-local. It never deletes, renames, changes permissions on, or writes into the legacy archive.

## 1. Inventory and map

```sh
stata-mcp migrate-central plan \
  --source "/path/to/Stata MCP Workspaces" \
  --output migration-map.toml
```

The command reads every `.project.json`, inventories independently owned files, and records counts, sizes, and a tree SHA-256. It creates no destination folders.

Review every `[[projects]]` entry. Set `action` to `migrate` or `skip`. For migrated projects, `target_project` must name an existing initialized Stata-MCP project and `artifact_dir` must exactly match that project's `.stata-mcp.toml`.

Initialize a destination when needed:

```sh
cd "/path/to/original/project"
stata-mcp project init --artifact-dir "analysis/stata" --name "Readable study name"
```

## 2. Apply the reviewed map

```sh
stata-mcp migrate-central apply --map migration-map.toml
```

Each exact legacy tree is copied to:

```text
<artifact_dir>/legacy-import/<migration-id>/source-tree/
```

The command refuses changed sources, path escapes, symlinks, incomplete decisions, uninitialized targets, and differing destination files. Identical files are retained, so an interrupted migration resumes safely.

Legacy `.runs/*.json` records are converted into the destination project's SQLite ledger and human-readable run tree. A legacy status of `completed` stays completed. Historical statuses that cannot prove successful execution become `interrupted` and retain their original status in the intent record. The exact source copy remains the archival authority.

Every migrated project receives `migration-report.json` with the reviewed hash, counts, conversion count, completion time, and source-preservation assertion. Keep the original archive until reports and project-local artifacts have been independently backed up and reviewed.

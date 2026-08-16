# `tools/deposit` — data-host migration tooling

Dev-only. **Not shipped in the wheel.** Run by the maintainer to migrate
the lytemaps data corpus off OSF onto Harvard Dataverse (primary) + Zenodo
(mirror), and to generate the in-package index the shipped package consumes.

See `../../MIGRATION_IMPLEMENTATION.md` for the full phase plan (M0–M8).

## Phase M0 — snapshot OSF (implemented)

Grab an immutable, checksummed local copy of every OSF-hosted byte
**before the OSF projects retire**. This is the one time-boxed phase.

```bash
# from the repo root:
python -m tools.deposit.snapshot_osf --dry-run     # show the plan, fetch nothing
python -m tools.deposit.snapshot_osf               # full pull (~public, no auth)
python -m tools.deposit.snapshot_osf --offline     # re-verify an existing snapshot
python -m tools.deposit.snapshot_osf --limit 2 -v  # smoke test: fetch 2 files
```

Scope: OSF projects `4mw3a` + `qpjx6` (138 files total; 137 in scope, the
1 `grh4d` file excluded per D3). No OSF token is needed — every in-scope
file is public. The run is idempotent and resumable: already-present files
are re-verified by sha256, not re-downloaded.

### Output (outside the repo, never committed)

Written to `$LYTEMAPS_SNAPSHOT_DIR` (default `~/.cache/lytemaps-migration/snapshot`):

- `<project>/<relpath>` — the raw bytes.
- `MANIFEST.jsonl` — one JSON line per file: `{project, file_id, relpath,
  bytes, md5, sha256}`; plus a `{skipped: true, reason}` line for `grh4d`.
- `CHECKSUMS.sha256` — a `sha256␠␠relpath` sidecar for fast re-verification.

`sha256` is computed locally on download (OSF exposes only md5); the
recorded md5 is checked against `osf.json` to prove byte-fidelity.

## Environment

| Var | Role | Phase |
| --- | --- | --- |
| `LYTEMAPS_SNAPSHOT_DIR` | snapshot location (never committed) | M0 |
| `DATAVERSE_TOKEN`, `ZENODO_TOKEN` | deposit credentials (never committed) | M3 |

## Adding a future dataset

Not yet — the stage/checksum/deposit subcommands land in M1. This README
grows with them.

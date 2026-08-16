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

## Phase M1 — deposit pipeline (`python -m tools.deposit <cmd>`)

Five host-agnostic subcommands replace the dead Heroku upload service.
`stage` / `checksum` are pure-local; the two push commands are auth-gated
and never mutate a host without a token (or without `--dry-run`).

```bash
# per dataset (e.g. tpl-SUIT), in order:
python -m tools.deposit stage    --source <repo|snapshot> --dataset tpl-SUIT
python -m tools.deposit checksum --dataset tpl-SUIT
python -m tools.deposit push-dataverse --dataset tpl-SUIT --dry-run   # plan
python -m tools.deposit push-dataverse --dataset tpl-SUIT             # [auth]
python -m tools.deposit mirror-zenodo  --dataset tpl-SUIT             # [auth]
python -m tools.deposit verify   --dataset tpl-SUIT   # pooch round-trip
```

| Command | Does | Auth |
| --- | --- | --- |
| `stage` | copy + BIDS-rename into `<staging>/<dataset>/`, emit `template_description.json` + `LICENSE` | no |
| `checksum` | dual-hash (D5) → `registry.partial.txt` (pooch-native sha256) + `mirror_index.partial.json` (md5+sha256) | no |
| `push-dataverse` | create/update the Harvard Dataverse dataset, publish, capture DOI | **yes** |
| `mirror-zenodo` | mirror to Zenodo, publish, capture version + concept DOI | **yes** |
| `verify` | `pooch`-fetch every file from both DOIs, re-checksum vs the registry | no |

DOIs land in **`dois.json`** (committed — public identifiers, not secrets).
Provenance lives in **`provenance/<source>.json`** (one per source): fixed
`Authors` / `License` / `SourceRepository` / `SourceCommit` /
`RequiresAcceptance` / `DataUseTerms`, merged with per-file entities into
each descriptor. The templates ship as stubs; the descriptor validator
fails until they are completed — that is the intended gate before M3.

**Scaffold status:** the machinery (CLI, descriptor emission + validation,
`entities.normalise` self-check, checksum, DOI ledger, dry-run call plans)
is complete and tested. The per-dataset copy/rename transforms (`_STAGERS`
in `stage.py`) and the live REST uploads (`_execute` in the push modules)
are wired in M2/M3 respectively.

## Environment

| Var | Role | Phase |
| --- | --- | --- |
| `LYTEMAPS_SNAPSHOT_DIR` | snapshot location (never committed) | M0 |
| `LYTEMAPS_STAGING_DIR` | staging tree location (never committed) | M1/M2 |
| `DATAVERSE_TOKEN` | Harvard Dataverse API token (never committed) | M3 |
| `DATAVERSE_SERVER`, `DATAVERSE_PARENT` | host + parent dataverse alias | M3 |
| `ZENODO_TOKEN` | Zenodo API token (never committed) | M3 |
| `ZENODO_SERVER` | host (use `sandbox.zenodo.org` to rehearse) | M3 |

## Adding a future dataset

1. Add `provenance/<source>.json` (copy an existing template; fill the
   stub fields).
2. Register a stager in `stage.py`'s `_STAGERS` mapping the dataset id to a
   `(source, dataset_root) -> [relpath, ...]` copy/rename function, and add
   the dataset → source entry to `DATASET_SOURCE`.
3. `stage` → `checksum` → `push-dataverse` → `mirror-zenodo` → `verify`.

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
and the per-dataset copy/rename transforms (`stagers.py`, wired M2) are
complete and tested. Only the live REST uploads (`_execute` in the push
modules) remain stubbed — they land in M3.

## Phase M2 — stage the corpus (`python -m tools.deposit.run_m2`)

One reproducible, idempotent run rebuilds every `<staging>/<dataset>/` tree
from the M0 snapshot **and** the neurocore repos, dual-hashes it, and emits
the corpus-level products. No host contact.

```bash
.venv/bin/python -m tools.deposit.run_m2 \
    --neurocore /Users/rastko/dev/neurocore
```

Nine deposits (§4.1): `annotations`, `tpl-civet`, `tpl-SUIT`, `tpl-ENIGMA`,
`tpl-hippunfold`, `tpl-fsLR` (neuromaps redundancy + hcp MSMAll deltas +
ENIGMA conte69), `tpl-fsaverage`, `tpl-MNI152`, `xfm-regfusion`. Each is a
sequence of `stage` passes (multi-lineage datasets accumulate; see
`stagers.PASSES`) then one `checksum`. The per-file transforms live in
`stagers.py`; every kept/dropped decision is logged to `.stagelog.json`.

Corpus products (written to the staging root, outside the repo):
- **`annotations.json`** — generated aggregation of the per-source
  provenance + the staged annotation file listing.
- **`DEDUP_REPORT.md`** — the kept-N / kept-R / dropped audit ledger
  ("count in == count out + dropped"), with a **Flags** section for
  decisions needing maintainer review before M3 (e.g. surface-type
  suffixes the source data does not encode).

**Unified provenance (author decision).** Annotation *sources* now use the
same `provenance/<source>.json` mechanism as templates — one file per source
(refs/comments/demographics folded into the schema), generated as stubs from
the legacy index and completed before M3. `annotations.json` is *derived*
from them, never hand-authored. The D3-restricted `grh4d` source (`spreng`)
is excluded automatically.

## Environment

| Var | Role | Phase |
| --- | --- | --- |
| `LYTEMAPS_SNAPSHOT_DIR` | snapshot location (never committed) | M0 |
| `LYTEMAPS_STAGING_DIR` | staging tree location (never committed) | M1/M2 |
| `DATAVERSE_TOKEN` | Harvard Dataverse API token (never committed) | M3 |
| `DATAVERSE_SERVER`, `DATAVERSE_PARENT` | host + parent dataverse alias | M3 |
| `DATAVERSE_CONTACT_EMAIL` | dataset contact e-mail (required to create/update; Dataverse mandates it, the descriptor does not carry it) | M3 |
| `DATAVERSE_SUBJECT` | `;`-separated controlled-vocab subject(s) (default "Medicine, Health and Life Sciences") | M3 |
| `ZENODO_TOKEN` | Zenodo API token (`deposit:write`+`deposit:actions`; never committed) | M3 |
| `ZENODO_SERVER` | host (use `sandbox.zenodo.org` to rehearse) | M3 |

## Adding a future dataset

1. Add `provenance/<source>.json` (copy an existing template; fill the
   stub fields).
2. In `stagers.py`: add a `DatasetSpec` to `DATASETS`, register a
   `(source, dataset_root) -> StageResult` stager in `STAGERS` keyed by
   `(dataset, pass_name)`, and add the pass to `run_m2.PASSES`.
3. `run_m2` (or `stage` → `checksum`) → `push-dataverse` → `mirror-zenodo`
   → `verify`.

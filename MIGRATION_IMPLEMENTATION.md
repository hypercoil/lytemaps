# `lytemaps` — Data-host migration: implementation plan

**Status:** draft for review
**Companion:** `MIGRATION.md` (the proposal this executes), `SPEC.md`, `IMPLEMENTATION.md`
**Audience:** library author, contributors

This document translates `MIGRATION.md` §8 into an executable, task-level plan: phase-by-phase deliverables, module skeletons, acceptance gates, the dependency graph, and rollback. Calendar durations are notional; the **phase ordering is normative** except where the dependency graph (§1) explicitly marks two phases as parallel. Decision references (D1–D6) and section references (§n) point into `MIGRATION.md` unless prefixed.

The migration ships as **`lytemaps 0.1.0`** — it is the Phase-D "OSF fallback becomes real" work the v0.1 spec deferred, now redirected off OSF entirely. It does **not** block the Phase A/B `0.0.4` cut (already shipped).

---

## 0. Ground rules

- **Repo:** all code work in `/Users/rastko/dev/diffprog/lytemaps/`. Source geometry read from `/Users/rastko/dev/neurocore/{ENIGMA,SUITPy,hcp-utils}` (read-only; never mutated).
- **Two work surfaces, kept separate:**
  - **Shipped package** (`src/lytemaps/…`) — the fetch-layer rewire. Goes in the wheel.
  - **Deposit tooling** (`tools/deposit/…`) — the one-shot-but-re-runnable ingestion pipeline. **Not** in the wheel; run by the maintainer to produce host deposits + the in-package index artefacts.
- **The index artefacts are the bridge.** `tools/deposit` *generates* `registry.txt` + `mirror_index.json` + `annotations.json` under `src/lytemaps/datasets/data/`; the shipped package *consumes* them. They are committed build products (like templateflow's skel), never hand-edited.
- **Reversibility invariant.** No shipping-code change lands until the deposits exist and verify (M3–M4 complete). OSF stays a live tertiary fallback until the final cutover (M8) deletes it. Phases M0–M4 touch zero shipping code.
- **Secrets.** Dataverse API token + Zenodo token live in the maintainer's environment (`DATAVERSE_TOKEN`, `ZENODO_TOKEN`), never committed. `tools/deposit` reads them from env; `.env.example` documents the names.
- **Python / typing / lint:** unchanged from `IMPLEMENTATION.md` §0 — `>=3.10`, new modules `mypy --strict`-clean, `ruff` 79-col. Deposit tooling is dev-only, held to the same lint but exempt from the wheel.
- **Definition of done per phase:** (a) deliverables exist, (b) acceptance criteria pass, (c) docstrings + CHANGELOG stub for any new public surface.

---

## 1. Phases at a glance

| Phase | Title | Notional | Touches shipping code? | Depends on |
| --- | --- | --- | --- | --- |
| **M0** | Preserve — snapshot OSF | 0.5 wk | no | — (**start immediately; on a clock**) |
| **M1** | Deposit tooling (`tools/deposit/`) | 1.5 wk | no | — (parallel with M0) |
| **M2** | Stage the corpus → `tpl-*` trees | 1 wk | no | M0 + M1 |
| **M3** | Deposit to Dataverse + Zenodo → DOIs | 0.5 wk | no | M2 |
| **M4** | Generate in-package index | 0.5 wk | no (adds data files) | M3 |
| **M5** | Mirror backend + fetch-time fallback | 1.5 wk | **yes** | M4 |
| **M6** | Licence-acceptance gate + CLI | 1 wk | **yes** | M4 (parallel with M5) |
| **M7** | Verification + parity | 0.5 wk | test-only | M5 + M6 |
| **M8** | Cutover + OSF removal | 0.5 wk | **yes** | M7 |

**Critical path:** M0/M1 (parallel) → M2 → M3 → M4 → M5 → M7 → M8 ≈ **6–7 weeks**.
M6 runs alongside M5. **M0 is the only time-boxed phase** (OSF sunset); it gates nothing but its own output must exist before M2, so it starts on day one regardless of where the rest stands.

---

## 2. Phase M0 — Preserve (snapshot OSF)

**Goal:** get an immutable, checksummed local copy of every OSF-hosted byte before OSF projects retire. Irreversible-on-a-clock; nothing else may consume OSF after this.

### 2.1 Deliverables

- **`tools/deposit/snapshot_osf.py`** (~120 LOC) — walks the current `src/lytemaps/datasets/data/osf.json` index, resolves each `[project, file_id]` pair through the existing `utils._osfify_urls` construction (reused **before** it's deleted in M5), downloads every file, and writes:
  - `snapshot/<project>/<original_relpath>` — the raw bytes (CIVET `.tar.gz`, template `.tar.gz`, the ~124 annotation `.func.gii`/`.nii.gz`, regfusion warp, hypercoil colormaps).
  - `snapshot/MANIFEST.jsonl` — one line per file: `{project, file_id, relpath, bytes, md5, sha256}`. sha256 is computed locally on download (OSF exposes md5; we add sha256 for the forward registry).
- **Scope:** projects `4mw3a` (templates + CIVET + regfusion + annotations) and `qpjx6` (hypercoil colormaps). **Exclude `grh4d`** (D3 — neuromapsLab-internal-only; not migrated). Record its exclusion in `MANIFEST.jsonl` as a skipped entry with reason, so the snapshot is self-documenting.
- **`snapshot/CHECKSUMS.sha256`** — plain `sha256  relpath` sidecar for a fast independent re-verify.

### 2.2 Acceptance

- `MANIFEST.jsonl` line count == `osf.json` file count minus the `grh4d` entries.
- Every recorded md5 matches the md5 in `osf.json` (proves we pulled the intended bytes, not a truncation).
- Re-running `snapshot_osf.py` against the local snapshot (offline mode) re-verifies all sha256 with zero re-download.
- The snapshot lives **outside** the repo tree (it's large + partly restricted-adjacent) — under `$LYTEMAPS_SNAPSHOT_DIR` (default `~/.cache/lytemaps-migration/snapshot`), not committed. Only `MANIFEST.jsonl` (metadata, no bytes) is optionally archived.

### 2.3 Notes / risks

- **Runs before M5's OSF deletion.** This is the *last* consumer of `utils._osfify_urls`; M5 deletes that code. Do M0 while it still exists.
- **OSF rate limits.** Sequential download with a polite delay + resume-from-manifest (skip already-verified files) so an interrupted run continues.
- **`grh4d` token path already removed** (Phase B). No token handling is reintroduced; the exclusion is intentional (D3).

---

## 3. Phase M1 — Deposit tooling (`tools/deposit/`)

**Goal:** build the reusable, host-agnostic ingestion pipeline that replaces the dead Heroku upload service (§7). Five subcommands under one CLI. Buildable in parallel with M0 (no dependency on the snapshot bytes — only on the *shape* of the corpus, which is known).

### 3.1 Deliverables

A `tools/deposit/` package (dev-only, not in the wheel) exposing `python -m deposit <subcommand>`:

- **`stage.py`** — `deposit stage --source <repo|snapshot> --dataset <tpl-id>`: copies source meshes into a per-dataset staging tree, renames to canonical BIDS entities (applying the D4 labelling: `space-{SUIT,SPM,FSL,MNISymC}`, `desc-MSMAll`, `desc-enigma`, `tpl-hippunfold`, `tpl-ENIGMA`), drops duplicate formats (§6.4 — one GIfTI per mesh), and writes `template_description.json` + `LICENSE` from a per-source provenance template (§3.5 below).
- **`checksum.py`** — `deposit checksum --dataset <tpl-id>`: computes md5 **and** sha256 (D5 dual-hash), emits per-dataset `registry.partial.txt` + `mirror_index.partial.json`.
- **`push_dataverse.py`** — `deposit push-dataverse --dataset <tpl-id>`: creates/updates the Harvard Dataverse dataset (D1) via native REST + SWORD, attaches files + dataset-level metadata from the descriptor, publishes → captures the **DOI**.
- **`mirror_zenodo.py`** — `deposit mirror-zenodo --dataset <tpl-id>`: deposits the identical tree to Zenodo via REST, publishes → captures the **DOI**.
- **`verify.py`** — `deposit verify --dataset <tpl-id>`: round-trips — `pooch`-fetches every file from **both** DOIs and re-checksums against the registry. This is the same `pooch` path the shipped package will use, so verify doubles as an integration test of the host wiring.
- **`provenance/` templates** — one per source (`enigma.json`, `suitpy.json`, `hcp.json`, `neuromaps-osf.json`, `hypercoil.json`, `civet.json`, `regfusion.json`) carrying the fixed Authors / License / ReferencesAndLinks / SourceRepository / SourceCommit / RequiresAcceptance / DataUseTerms. `stage` merges these with per-file entity data to emit each descriptor.
- **`README.md`** in `tools/deposit/` — the run order, the env vars, and "how to add a future dataset."

### 3.2 CLI skeleton

```python
# tools/deposit/__main__.py
import argparse
from . import stage, checksum, push_dataverse, mirror_zenodo, verify

def main() -> int:
    p = argparse.ArgumentParser(prog="deposit")
    sub = p.add_subparsers(dest="cmd", required=True)
    for mod, name in [
        (stage, "stage"), (checksum, "checksum"),
        (push_dataverse, "push-dataverse"),
        (mirror_zenodo, "mirror-zenodo"), (verify, "verify"),
    ]:
        mod.add_parser(sub.add_parser(name))
    args = p.parse_args()
    return args.func(args)
```

### 3.3 The DOI ledger

`push-dataverse` / `mirror-zenodo` append to **`tools/deposit/dois.json`** — the single source of truth mapping `dataset → {dataverse_doi, zenodo_doi, published_utc}`. M4 reads this ledger to bake the DOIs into the shipped package. This file **is** committed (DOIs are public identifiers, not secrets).

### 3.4 Acceptance

- `deposit stage --source /Users/rastko/dev/neurocore/SUITPy --dataset tpl-SUIT` produces a staging tree whose filenames all parse cleanly through `lytemaps.entities.normalise` (assert via a `stage` self-check that imports the shipped parser).
- Descriptor schema validation passes: every emitted `template_description.json` has non-empty `Authors`, `License`, `LicenseFile`, `SourceRepository`, `SourceCommit`; HCP-lineage descriptors additionally carry `RequiresAcceptance: true` + `DataUseTerms` (§6.3).
- `deposit checksum` output for a dataset is deterministic (same bytes → same registry) and round-trips through `pooch`'s registry loader.
- `push-dataverse` / `mirror-zenodo` are **idempotent** — re-running against an already-published dataset updates in place (new version) rather than duplicating.
- Dry-run mode (`--dry-run`) on the two push commands prints the API calls without mutating any host.

### 3.5 Descriptor emission (the provenance contract, §3.2)

`stage` writes the extended templateflow schema. Fixed fields come from `provenance/<source>.json`; per-file entities (`den`, `space`, `hemi`, `suffix`) populate the `den`/`space` sub-objects. Example emitted for `tpl-SUIT` in `MIGRATION.md` §3.2. New-vs-templateflow keys (`LicenseFile`, `SourceRepository`, `SourceCommit`, `DataUseTerms`, `RequiresAcceptance`) are always written (null where inapplicable) so the shipped descriptor reader can assume their presence.

### 3.6 Notes / risks

- **Dataverse SWORD vs native REST.** Native REST (`/api/dataverses/{alias}/datasets` + `/api/datasets/{id}/add`) gives finer per-file control and returns sha256/md5 in the file metadata response — we prefer it and use SWORD only if a metadata field is REST-inaccessible. `push_dataverse.py` isolates this behind one `_upload_file()` so a backend swap is local.
- **Zenodo "new version" semantics.** Zenodo mints a fresh DOI per version but provides a stable *concept DOI*. Record **both** in `dois.json`; `pooch` resolves the concrete version DOI. Baking the concept DOI as a comment lets a future re-deposit find its lineage.
- **Harvard Dataverse dataset-size / file-count limits.** The annotation corpus is ~124 small files; within limits. If a single dataset approaches a cap, `stage` can shard by `source-` (the grouping in §4.1 already keeps annotations as one collection — revisit only if it fails).

---

## 4. Phase M2 — Stage the corpus

**Goal:** run M1's `stage` + `checksum` against the M0 snapshot **and** the neurocore repos to produce the complete set of deposit-ready `tpl-*` trees. Pure data reorganisation; no host contact yet.

### 4.1 Deliverables

For each dataset in §4.1 of the proposal — `tpl-civet`, `tpl-SUIT`, `tpl-ENIGMA`, `tpl-hippunfold`, `tpl-fsLR` (MSMAll deltas + neuromaps-lineage redundancy copies), the `fsaverage`/`MNI152` redundancy copies, `xfm-regfusion`, and `annotations` — a staged tree containing:

- BIDS-entity-named mesh/volume files (D4 labelling, one GIfTI per mesh).
- `template_description.json` + `LICENSE`.
- `registry.partial.txt` + `mirror_index.partial.json` (dual-hash).

Plus the corpus-level products:
- **`annotations.json`** (the corpus provenance index — §3.2: `source`/`refs`/`comments`/`demographics` promoted to required, one block per source; hypercoil colormaps folded in under `source-hypercoil`).
- **`staging/DEDUP_REPORT.md`** — a generated log of every §2.3 classification decision actually applied: which neurocore meshes were kept as `N` (net-new), which as `R` (`desc-`-tagged redundancy), and which duplicate formats were dropped. This makes the "mirror everything, drop nothing silently" rule auditable (satisfies the `MIGRATION.md` "no silent caps" discipline).

### 4.2 Acceptance

- Every §2.3 net-new surface (cerebellar SUIT pial/white + 3 registration variants, ENIGMA subcortex + composite, HippUnfold hipp/dentate, fsLR MSMAll pial/white/flat) is present exactly once in the staged trees.
- Every §2.3 redundancy surface is present and `desc-`-tagged so it cannot collide with a neuromaps-lineage or templateflow path.
- No two staged files share a path (assert: staged relpath set is unique across all datasets).
- HCP-lineage datasets (hcp-utils S1200 surfaces; ENIGMA conte69 lineage) carry `RequiresAcceptance: true`.
- `DEDUP_REPORT.md` accounts for every source mesh: kept-N, kept-R, or dropped-duplicate-format with reason. Count in == count out + dropped.
- md5 of each migrated OSF file matches the M0 `MANIFEST.jsonl` md5 (proves staging didn't corrupt bytes — critical for the parity guarantee G1).

### 4.3 Notes / risks

- **Both lineages retained (per author decision).** The neuromaps-OSF template copies **and** the neurocore `desc-enigma` cortical copies of the same space coexist; §2.3 labelling keeps them distinct. `DEDUP_REPORT.md` must show both, not silently prefer one.
- **Format canonicalisation is lossy by design** (§6.4) — ENIGMA's FreeSurfer-binary / `.obj` / VTK parallels are dropped. `lytemaps.images`/`lytemaps.civet` reconstruct on demand. The report lists each drop so it's a decision, not an accident.
- **The MSMAll midthickness lineage split** (§2.3 row `N*`): hcp-utils fsLR-32k MSMAll midthickness is kept as net-new (`desc-MSMAll`) *distinct* from templateflow's Van Essen-average midthickness. Verify the two are not accidentally deduped.

---

## 5. Phase M3 — Deposit to hosts

**Goal:** publish every staged dataset to Harvard Dataverse (primary, D1) and Zenodo (mirror), capturing DOIs. First irreversible *public* step (published DOIs are permanent).

### 5.1 Deliverables

- Every staged dataset published to **Harvard public Dataverse** → DOI recorded in `dois.json`.
- Every staged dataset mirrored to **Zenodo** → DOI recorded in `dois.json`.
- `deposit verify` green for every dataset against **both** hosts.
- A short `tools/deposit/DEPOSIT_LOG.md` capturing what was published when, and the concept-vs-version DOI for each Zenodo record.

### 5.2 Acceptance

- `dois.json` has a `{dataverse_doi, zenodo_doi}` pair for every dataset in §4.1 — no nulls.
- `deposit verify --all` fetches every file from both DOIs via `pooch` and every sha256 matches the registry.
- A `pooch`-resolvable smoke fetch works from a clean cache: `pooch.retrieve("doi:<dataverse_doi>/<one_file>", known_hash="sha256:…")` succeeds, and the same with the Zenodo DOI.

### 5.3 Notes / risks

- **Publish order: Dataverse first, then Zenodo.** If Zenodo fails, Dataverse (the primary) still stands and the mirror can be retried; the reverse would leave the primary missing.
- **DOI permanence.** Once published, a dataset can be *versioned* but not deleted. Stage + `verify` locally **before** `push` — treat M2 acceptance as the gate. `--dry-run` first.
- **Metadata completeness.** Harvard Dataverse requires certain citation metadata (author, contact, description) to publish. `stage` sources these from the descriptor; `push-dataverse --dry-run` surfaces any missing required field before the real publish.

---

## 6. Phase M4 — Generate the in-package index

**Goal:** turn the deposited layout + DOI ledger into the three committed artefacts the shipped package consumes (§3.3). This is the hand-off from tooling to package.

### 6.1 Deliverables

Under `src/lytemaps/datasets/data/` (committed):

- **`registry.txt`** — `pooch`-native registry: `relative/path  sha256:<hash>` per file, **plus** the legacy `md5:<hash>` retained for one release (D5 dual-hash, for `NEUROMAPS_DATA` cache-hit continuity). Concatenation of the per-dataset `registry.partial.txt` from M2, filtered to published files.
- **`mirror_index.json`** — the offline entity→path index the mirror backend's `try_match` consults (no network), structurally mirroring `templateflow.api.ls`. Keys are canonical `lytemaps.entities`; values map to relpaths + which dataset/DOI they belong to.
- **`hosts.json`** — `{dataset → {dataverse_doi, zenodo_doi}}`, copied from `tools/deposit/dois.json`. The mirror backend reads this to build its two `pooch.create(base_url="doi:…/")` objects.
- **`annotations.json`** — the finalised corpus provenance index from M2 (replaces the annotation half of the retired `osf.json`).
- **Retire `osf.json`** — moved to `osf-legacy.json` for one release (parallels the Phase B `osf-legacy.json` precedent), then deleted in M8.

### 6.2 Acceptance

- `pooch`'s registry loader parses `registry.txt` without error; every entry has a sha256 (md5 optional).
- `mirror_index.json` round-trips: for each dataset, a `try_match`-shaped query for a known file resolves to exactly that file's relpath, offline.
- Every relpath in `mirror_index.json` / `registry.txt` exists in some published dataset in `hosts.json` (no dangling index entries).
- Every file the M2 staging produced (minus the `grh4d` exclusion) appears in the index (no silently-dropped resources — cross-check against `DEDUP_REPORT.md`).

### 6.3 Notes / risks

- **Generated, never hand-edited.** A regeneration script (`tools/deposit/build_package_index.py`) produces all four files from `dois.json` + the per-dataset partials, so a re-deposit re-emits them deterministically. CI can assert "index matches a fresh regeneration" to catch drift.
- **Cache-key continuity (G1).** The `pooch` cache is keyed by filename + hash. Keeping `NEUROMAPS_DATA` as the cache env and retaining md5 during the dual-hash window means existing users' caches hit without re-download for unchanged files. sha256-only cutover happens in M8.

---

## 7. Phase M5 — Mirror backend + fetch-time fallback

**Goal:** the first shipping-code phase. Complete `fetch.py`'s Phase-D OSF stub as a real **mirror** backend, and add the fetch-time (not just index-miss) fallback. Delete OSF URL construction.

### 7.1 Deliverables

- **`src/lytemaps/datasets/mirror.py`** (rename of `_osf.py`, ~250 LOC) — the mirror backend, a structural twin of `templateflow.py`:
  - `try_match(query) -> MatchResult` — reads `mirror_index.json` **offline**; returns matching relpaths. Same `MatchResult` dataclass shape as the templateflow adapter, so `fetch.py` treats both symmetrically.
  - `fetch(query) -> list[Path]` — resolves via two `pooch` objects in order: Dataverse (`doi:<dataverse_doi>/`), then Zenodo (`doi:<zenodo_doi>/`) on any Dataverse failure. Both `env="NEUROMAPS_DATA"`, `path=pooch.os_cache("neuromaps")` (cache-key continuity).
  - Keeps the BIDS filename parse/complete helpers from `_osf.py`; drops all OSF-API traversal (`get_url`, `generate_release_json`).
- **`src/lytemaps/datasets/utils.py`** — delete `_osfify_urls`, `OSF_API`, `BASE_URL`, `RESTRICTED = ["grh4d"]`, and the OSF-URL branch of `_disaggregate_resources`. Replace the two `pooch.create` calls with a `_mirror_pooch(host)` factory reading `hosts.json`. Keep `get_data_dir`, `Bunch`, `_md5_sum_file`; add `_sha256_sum_file`.
- **`src/lytemaps/datasets/fetch.py`** — complete the stub (currently `fetch.py:192-200` raises `NotImplementedError`):
  - `_try_osf`/`_OSFMatchResult` → `mirror_backend.try_match` / the shared `MatchResult`.
  - **Fetch-time fallback (the new behaviour):** wrap the templateflow `fetch` call (currently `fetch.py:183`) so an S3/download exception — not only a negative `try_match` — drops through to the mirror. On mirror-served fallback for a templateflow-primary space, set `source='mirror'` on the returned spec (§4.2 redundancy semantics: same space/topology, possibly different header bytes).
- **`src/lytemaps/datasets/atlases.py`** — `fetch_civet`/`fetch_regfusion` route to the mirror backend (per-file, not `.tar.gz`); `fetch_fsaverage`/`fetch_fslr`/`fetch_mni152` delegate to templateflow first, mirror on fetch failure.
- **`src/lytemaps/datasets/annotations.py`** — point `ANNOTATIONS_FNAMES`/registry at `annotations.json`; fetch via the mirror `pooch`.
- **`src/lytemaps/datasets/contributions.py`** — remove the Heroku `upload_annotation` path (SPEC §NG6); `upload_annotation` drops from `datasets/__init__.__all__`.
- **`pyproject.toml`** — pin `pooch >=1.7` (DOI/Dataverse `DataverseRepository` support). No new runtime deps.

### 7.2 Fetch-order skeleton (the load-bearing change)

```python
# datasets/fetch.py — inside fetch(), replacing lines ~179-200
if context != "annotation":
    tf_match = tf_backend.try_match(q)
    if tf_match.found:
        try:
            paths = tf_backend.fetch(q)                 # primary, byte-authoritative
            return _shape_return(paths, query=q, source="templateflow", ...)
        except Exception as exc:                        # NEW: S3 outage / download failure
            _log_fallback(q, exc, verbose)              # → drop through to mirror

# mirror: index-miss OR templateflow fetch failure both land here
mirror_match = mirror_backend.try_match(q)
if mirror_match.found:
    _license_gate(q, mirror_match)                      # M6: raises if gated + unaccepted
    paths = mirror_backend.fetch(q)                     # Dataverse → Zenodo
    return _shape_return(paths, query=q, source="mirror", ...)

raise FileNotFoundError(f"No backend matched {q}. Tried templateflow, Dataverse, Zenodo.")
```

### 7.3 Acceptance

- `fetch_surface(template='fsLR', density='32k', hemi='L')` returns a templateflow path, **no** mirror traffic, while templateflow is reachable (precedence preserved).
- A **simulated** templateflow `fetch` exception (monkeypatched) routes the same query to the mirror and returns a valid path with `source='mirror'`.
- `fetch_surface(template='civet', density='41k', hemi='L')` (not in templateflow) resolves via the mirror, `source='mirror'`.
- A net-new query (`fetch_surface(template='SUIT', space='FSL', suffix='pial', …)`) resolves via the mirror — content templateflow never had.
- `grep -r "osfstorage\|files.osf.io\|_osfify\|grh4d" src/lytemaps` returns nothing (OSF fully excised from shipping code).
- Every legacy `fetch_*` entry point still imports and returns the same *shape* it did pre-migration.
- `mypy --strict src/lytemaps/datasets/{mirror,fetch}.py` clean.

### 7.4 Notes / risks

- **Symmetric backends make the fetcher simple.** Because `mirror.MatchResult` == `templateflow.MatchResult`, `fetch.py` needs no per-backend special-casing beyond the try/except fallback. Hold this invariant.
- **Two `pooch` objects, tried in order** — one `Pooch` = one `base_url`, so Dataverse and Zenodo are separate objects. A thin `for host in (dataverse, zenodo): try: return host.fetch(...)` wrapper; the final failure names both DOIs.
- **`source='mirror'` is the honesty signal** for the byte-non-identity caveat (§4.2). Downstream code that must have templateflow-curated bytes can inspect it.

---

## 8. Phase M6 — Licence-acceptance gate + CLI

**Goal:** the awareness gate (G7, §6.5). Metadata-driven, generalises beyond HCP. Runs alongside M5; both land in `0.1.0`.

### 8.1 Deliverables

- **`src/lytemaps/datasets/licenses.py`** (~180 LOC):
  - Reads `RequiresAcceptance` / `License` / `DataUseTerms` from the mirror descriptors (via `mirror_index.json` → dataset → descriptor).
  - `require_accepted(group) -> None` — raises `LicenseAcceptanceRequired` (message names the terms, the restriction e.g. *non-commercial only*, and the exact CLI command) unless the group is recorded accepted.
  - `record_acceptance(group)` / `is_accepted(group)` — persist to `platformdirs.user_config_dir('lytemaps')/accepted-licenses.json` (`{group, license_id, accepted_utc}`).
  - Honours `LYTEMAPS_ACCEPT_LICENSE` (comma-separated groups or `all`) for headless/CI.
  - `LicenseAcceptanceRequired(Exception)` exported from `lytemaps.datasets`.
- **`src/lytemaps/cli.py`** + **`src/lytemaps/__main__.py`** (~150 LOC):
  - `lytemaps hcp view-license` — prints licence + `DataUseTerms` + acknowledgement from the descriptor.
  - `lytemaps hcp accept-license` — records acceptance for the `hcp` group.
  - `lytemaps licenses list` — every gated group + accepted/unaccepted state.
  - The group noun (`hcp`) is the licence *group*, so one acceptance covers every HCP-lineage dataset.
- **`pyproject.toml`** — add `platformdirs` runtime dep; add `[project.scripts] lytemaps = "lytemaps.cli:main"`.
- Wire `_license_gate(...)` into `fetch.py` (M5 §7.2) before any gated mirror fetch returns.

### 8.2 Acceptance

- Fetching an HCP-lineage surface with no acceptance on record raises `LicenseAcceptanceRequired` whose message contains `lytemaps hcp accept-license`.
- After `lytemaps hcp accept-license` (or `LYTEMAPS_ACCEPT_LICENSE=hcp`), the same fetch succeeds.
- `lytemaps hcp view-license` prints the WU-Minn acknowledgement + terms URL.
- A permissive dataset (BSD/MIT) never triggers the gate.
- Flipping `RequiresAcceptance: true` on a *non-HCP* dataset's descriptor gates it under its own group with zero code change (generality check).
- `mypy --strict src/lytemaps/{cli,datasets/licenses}.py` clean.

### 8.3 Notes / risks

- **Acceptance is per-machine, per-user** (config dir), not per-repo — matches how a user "agrees to terms." CI accepts via env; document that accepting in CI asserts the operator vetted the terms.
- **Gate fires at fetch time, not import time** — `import lytemaps` never blocks. Only fetching gated bytes does.
- **Precedent noted in the message.** The `view-license` text states templateflow already redistributes HCP-derived fsLR content (D2 rationale), so the gate is about *awareness*, not a novel legal claim.

---

## 9. Phase M7 — Verification + parity

**Goal:** prove G1 (zero user-visible change) and G2 (templateflow precedence + outage survivability) before cutover. Test-only; no shipping-code change beyond test files.

### 9.1 Deliverables (three tiers, per SPEC §11.7 / `IMPLEMENTATION.md` §8.1)

- **Offline tier** (`tests/`, every PR, no network):
  - `mirror.try_match` returns correct offline paths from `mirror_index.json`.
  - **Precedence:** an fsLR/fsaverage/MNI152 query resolves to templateflow, not the mirror, while templateflow is reachable.
  - **Fetch-time fallback:** a monkeypatched templateflow `fetch` exception routes to the mirror and yields `source='mirror'`.
  - **Descriptor schema:** required Authors/License/provenance present for every dataset in `mirror_index.json`.
  - **Licence gate:** gated resource raises unaccepted, resolves after recorded acceptance / env.
- **Network tier** (`@pytest.mark.network`, nightly): real fetch of one file per dataset from **both** Dataverse and Zenodo; sha256 match; Zenodo-fallback exercised by forcing a Dataverse miss.
- **Parity tier** (release-candidate): each legacy `fetch_*` returns bytes **identical** to the M0 snapshot (`MANIFEST.jsonl` sha256) for OSF-lineage content.

### 9.2 Acceptance

- Full offline suite green on Python 3.10/3.12/3.13/3.14.
- Network tier green nightly against both hosts.
- Parity tier: every migrated OSF file fetched through the new path sha256-matches its M0 snapshot. Any mismatch **blocks cutover**.
- The precedence assertion proves the mirror is never hit for a templateflow-reachable query (G2).

### 9.3 Notes / risks

- **Parity is the G1 gate.** Bytes must be identical for OSF-lineage content; the only sanctioned non-identity is a templateflow-primary space served via fallback (`source='mirror'`), which parity tests exclude by construction (they compare mirror-lineage to snapshot-lineage, same bytes).

---

## 10. Phase M8 — Cutover + OSF removal

**Goal:** make Dataverse the live default, delete OSF from the codebase, drop the dual-hash. Ships `0.1.0`.

### 10.1 Deliverables

- Flip the mirror default host to Dataverse (already primary in wiring; this removes any remaining OSF tertiary fallback).
- Delete `osf-legacy.json`, any lingering OSF references, and the md5 half of `registry.txt` (sha256-only, D5 completion).
- **CHANGELOG.md** `0.1.0` entry: host migration, neurocore geometry incorporation, licence gate + CLI, OSF removal, dual→sha256 cutover.
- **README.md**: update the "OSF fallback" language to "Dataverse+Zenodo mirror"; document the licence CLI; refresh the roadmap.
- **SPEC.md** cross-reference: mark §11.4 (the OSF/Zenodo deferral) resolved, pointing to this migration.
- `0.1.0` PyPI release (`python -m build`, `twine upload`; author holds credentials).

### 10.2 Acceptance

- `grep -ri "osf" src/lytemaps` returns only historical prose (e.g. CHANGELOG), no live code path.
- `registry.txt` is sha256-only.
- Fresh `pip install lytemaps==0.1.0` in a clean venv fetches a net-new surface (SUIT pial) and a redundancy surface (fsLR via templateflow) on Python 3.10–3.14.
- The `lytemaps` console script exists and `lytemaps licenses list` runs.

### 10.3 Notes / risks

- **OSF may already be gone.** If OSF sunsets before M8, the tertiary fallback is simply dead — harmless, since Dataverse+Zenodo are the live path. M8 just tidies the reference.
- **Post-migration sprint** (`MIGRATION.md` §11, `lytemaps.facade`) is explicitly *out of scope* here. M5's `datasets/__init__.py` re-export structure is the only forward-looking hook (kept clean for the later facade split), noted but not acted on.

---

## 11. Cross-cutting concerns

### 11.1 Environment variables
| Var | Role | Introduced |
| --- | --- | --- |
| `NEUROMAPS_DATA` | `pooch` cache dir (**retained** for cache-hit continuity, G1) | existing |
| `LYTEMAPS_DATA` | documented alias of `NEUROMAPS_DATA` | M5 |
| `LYTEMAPS_ACCEPT_LICENSE` | headless licence acceptance (groups / `all`) | M6 |
| `LYTEMAPS_SNAPSHOT_DIR` | M0 snapshot location (tooling only) | M0 |
| `DATAVERSE_TOKEN`, `ZENODO_TOKEN` | deposit credentials (tooling only, never committed) | M1 |

### 11.2 Caching
Cache stays keyed by `NEUROMAPS_DATA` + filename + hash. Dual-hash window (M4→M8) preserves hits for unchanged files. Tests isolate via `tmp_path`.

### 11.3 CI
Offline tier on every PR (3.10/3.12/3.13/3.14). Network + parity tiers nightly. Add an "index freshness" job: regenerate the in-package index from `dois.json` and assert no diff (catches hand-edits / drift, §6.3).

### 11.4 Rollback per phase
M0–M4 produce artefacts only; discardable. M5/M6 land behind the network-marker + parity gate; revert = git revert (OSF still live until M8). M8 is the point of no return — gated on M7 parity green.

---

## 12. Dependency graph / critical path

```
M0 (snapshot OSF, on a clock) ─┐
                               ├─► M2 (stage) ─► M3 (deposit) ─► M4 (index) ─┬─► M5 (backend) ─┐
M1 (deposit tooling) ──────────┘                                            └─► M6 (gate) ─────┴─► M7 (verify) ─► M8 (cutover)
```

- **Start today:** M0 **and** M1 in parallel (M0 is time-boxed; M1 has no data dependency).
- **Serial spine:** M2→M3→M4 (each consumes the prior's output).
- **M5 ∥ M6** after M4; both gate M7.
- **M8** only after M7 parity is green.

---

## 13. Immediate next actions

1. **Kick off M0 now** — write `tools/deposit/snapshot_osf.py` and pull `4mw3a` + `qpjx6` (exclude `grh4d`) into `$LYTEMAPS_SNAPSHOT_DIR`, before OSF projects retire. This is the one irreversible-on-a-clock step.
2. **In parallel, scaffold `tools/deposit/`** (M1) — the five subcommands + `provenance/` templates + `dois.json` ledger. No host contact yet; build `stage`/`checksum` first so M2 can run the moment M0's snapshot lands.
3. **Obtain host credentials** — a Harvard Dataverse account + API token and a Zenodo token, stored in the maintainer's env. Needed before M3, not before M1/M2.

Everything downstream follows the graph in §12.

---

*End of plan.*

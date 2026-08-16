# `lytemaps` — Data-host migration + neurocore incorporation plan

**Status:** proposal for review
**Audience:** library author, contributors
**Companion docs:** `SPEC.md` (v0.1 rewrite), `IMPLEMENTATION.md` (phase tracker)
**Supersedes:** SPEC §11.4 ("annotations stay on OSF for v0.1; Zenodo a v0.2 candidate") — OSF is retiring its *projects* feature, so the host move is now forced rather than optional.

---

## 0. Executive summary

Three coupled changes, one migration:

1. **Move the data host off OSF.** OSF is retiring project storage. Everything currently under OSF project `4mw3a` (+ restricted `grh4d`, + hypercoil `qpjx6`) moves to **Dataverse as primary host** with a **Zenodo mirror**. `pooch` stays the fetcher (no DataLad); both hosts are reachable by DOI, which `pooch` resolves natively.
2. **Incorporate the surface-mesh geometry from `neurocore/{ENIGMA, SUITPy, hcp-utils}`** — but **only the geometry templateflow does not already serve** (see the dedup table in §2.3). This adds cerebellar, subcortical, hippocampal, and fsLR pial/white/flat surfaces that no upstream currently exposes through one API.
3. **Raise every mirror to templateflow-level organisation and standards** — BIDS-entity filenames, a per-dataset `template_description.json` carrying explicit `Authors` / `License` / `ReferencesAndLinks` / provenance, and a sibling `LICENSE` file — *minus* DataLad. `pooch` + a shipped offline index replaces the templateflow skel.

**The load-bearing rule:** real templateflow stays the *primary* source for anything it indexes. But the mirror is a **complete fallback, not just a gap-filler** — it re-hosts the templateflow surfaces lytemaps actively serves too, so a templateflow S3 outage is survivable. So the fallback fires on **two** conditions: templateflow doesn't index the resource, *or* templateflow indexes it but the fetch fails (S3 unreachable). This plan makes the mirror backend's query/return contract *identical* to the templateflow adapter's, so the unified fetcher (`datasets/fetch.py`) treats them symmetrically: templateflow first, mirror second, both offline-indexed, only the chosen one downloads — with the mirror also catching templateflow *fetch-time* failures, not only index misses.

**License-awareness gate.** Some incorporated data carry non-permissive redistribution terms (HCP Open Access Data Use Terms; any NC-only licence). Rather than silently serving them, lytemaps *raises until the consumer has explicitly viewed and accepted the terms* via a CLI (`lytemaps hcp view-license` / `lytemaps hcp accept-license`); after acceptance the gate is recorded and fetching proceeds. This ensures downstream users are aware of (e.g.) NC restrictions before they build on the data (§6.3).

---

## 1. Goals, non-goals, constraints

### Goals
- **G1.** Zero user-visible API change. Every `fetch_*` returns identical bytes from the new host; caches (keyed by `NEUROMAPS_DATA`) don't re-download where content is unchanged.
- **G2.** templateflow stays *primary* for indexed resources and is never shadowed by the mirror while it is reachable; the mirror is a **full redundancy layer** that also survives a templateflow S3 outage (fetch-time fallback), not merely a gap-filler.
- **G3.** Every mirrored dataset ships explicit, machine-readable licence + provenance + authorship, one descriptor per template, one `LICENSE` file per dataset.
- **G4.** Two independent hosts with independent DOIs (Harvard public Dataverse primary, Zenodo mirror); loss of either still resolves.
- **G5.** Incorporate the neurocore geometry under the same fetcher surface — the surfaces templateflow lacks *and* (for redundancy) the ones it also serves.
- **G6.** `pooch` remains the only fetch dependency; no DataLad, no git-annex.
- **G7.** Non-permissive data (HCP terms, NC-only) is served only after an explicit, recorded licence acceptance, so consumers cannot unknowingly build on restricted data.

### Non-goals
- **NG1.** No new resampling/transform capability (that's SPEC Phase C).
- **NG2.** No re-mirroring of anything templateflow already serves (see §2.3 — most ENIGMA cortical surfaces are dropped as duplicates).
- **NG3.** No revival of the Heroku upload service; a scripted deposit workflow replaces it (§7).
- **NG4.** No format proliferation — one canonical GIfTI per mesh (ENIGMA's parallel FreeSurfer-binary / CIVET-`.obj` / VTK copies are not carried; §6.4).
- **NG5.** No API-namespace restructuring in *this* migration — see §11.

### Hard constraints
- OSF *projects* sunset → snapshot-before-teardown is on a clock (§8, step 1 first).
- HCP-derived surfaces (hcp-utils S1200; ENIGMA conte69 lineage) carry **HCP Open Access Data Use Terms**, *not* a code licence — redistribution must reproduce the acknowledgement and terms (§6.3). This is the one genuine licensing risk in the set.

---

## 2. What migrates

### 2.1 The existing OSF corpus (must move — OSF is going away)

**Scope rule:** migrate *every* resource currently indexed in `osf.json` **except the neuromapsLab-internal-only ones** (the restricted `grh4d` project). The templateflow-covered templates are **kept in the mirror** (not dropped) — they are the S3-outage fallback copy; templateflow still serves them first while reachable.

| OSF content | Project | Shape today | Target |
| --- | --- | --- | --- |
| CIVET surfaces (41k, 164k) | `4mw3a` | per-density `.tar.gz` | `tpl-civet/` (templateflow-org). **Not in templateflow** → we are the only host. |
| fsaverage / fsLR / MNI152 templates | `4mw3a` | per-density `.tar.gz` | **Re-host as redundancy** — templateflow serves these first, but the mirror keeps a byte-identical fallback copy (§2.3). Legacy `fetch_fsaverage`/`fetch_fslr`/`fetch_mni152` still delegate to templateflow first. |
| regfusion warps | `4mw3a` | single `.tar.gz` | `xfm/` dataset with descriptor; keep OSF-lineage provenance. |
| ~124 annotations (neuromaps brain-map corpus) | `4mw3a` | per-file `.func.gii`/`.nii.gz` | `annotations/` corpus on Dataverse+Zenodo; provenance in `annotations.json` (`refs`/`comments`/`demographics` per source). |
| 1 restricted annotation | `grh4d` | token-gated | **Excluded** — neuromapsLab-internal-only; not migrated (resolves prior D3). |
| hypercoil RGBA colormaps | `qpjx6` | per-file 4-D `.func.gii` | fold into `annotations/` under `source-hypercoil`. |

### 2.2 The neurocore incorporation (candidate geometry)

Confirmed geometry inventory (vertices+faces verified) across the three repos:

- **ENIGMA** (`enigmatoolbox/datasets/surfaces/`, BSD-3-Clause, Larivière et al. 2021 *Nat Methods*): conte69-32k, fsaverage/6/5 (+ spheres), **subcortical (sctx, 25,910 v)**, **fsa5+subcortex composite (36,152 v)**, **HippUnfold canonical hipp/dentate**.
- **SUITPy** (`SUITPy/surfaces/`, MIT + acknowledgement clause, Diedrichsen/King/Zhi; templates: Diedrichsen 2006, Diedrichsen & Zotow 2015): cerebellar **PIAL/WHITE in SUIT, SPM, FSL, MNISymC** spaces + **FLAT** (28,935 v, cerebellum-only, not L/R split).
- **hcp-utils** (`hcp_utils/data/`, MIT code / **HCP Data Use Terms on the meshes**, S1200 group avg via BALSA `pkXDZ`): fs_LR-32k **MSMAll** midthickness/pial/white/inflated/very_inflated/flat/sphere, L+R.

### 2.3 templateflow overlap — classify, don't drop

Verified directly against the templateflow 25.1.2 skel. We **mirror the whole set**; the overlap analysis no longer decides *whether* to host a surface, only *how to label its provenance* so redundancy copies and net-new coverage coexist without filename collisions. Two classes:

- **Redundancy (R)** — templateflow also serves this space/density. We keep a fallback copy so an S3 outage is survivable. Byte-identical templateflow fallback comes from the migrated neuromaps-OSF templates (§2.1); neurocore surfaces of the same space are additionally kept under a provenance `desc-<source>` so they don't collide with the neuromaps-lineage copy.
- **Net-new (N)** — no templateflow equivalent; the mirror is the *only* API host.

| neurocore geometry | In templateflow? | Class | Target labelling |
| --- | --- | --- | --- |
| ENIGMA conte69-32k (cortex + sphere) | ✅ `tpl-fsLR den-32k` | R | `tpl-fsLR ... desc-enigma` |
| ENIGMA fsaverage / fsa6 / fsa5 (cortex + sphere) | ✅ `tpl-fsaverage` 164k/41k/10k | R | `tpl-fsaverage ... desc-enigma` |
| **ENIGMA subcortical `sctx`** | ❌ absent | N | `tpl-ENIGMA` (subcortex) |
| **ENIGMA fsa5+subcortex composite** | ❌ absent | N | `tpl-ENIGMA desc-fsa5sctx` |
| **ENIGMA HippUnfold canonical hipp/dentate** | ❌ absent | N | `tpl-hippunfold` (already BIDS-named upstream) |
| **SUITPy PIAL/WHITE (SUIT/SPM/FSL/MNISymC)** | ❌ `tpl-SUIT` = flat + atlases only | N | `tpl-SUIT` pial/white, `space-{SUIT,SPM,FSL,MNISymC}` |
| SUITPy FLAT | ⚠️ `tpl-SUIT_flat.surf.gii` exists | R | `tpl-SUIT ... desc-suitpy` (keep; provenance-distinct) |
| **hcp-utils fsLR pial / white / flat (MSMAll)** | ❌ `tpl-fsLR` 32k has none | N | `tpl-fsLR desc-MSMAll` pial/white/flat |
| hcp-utils fsLR midthickness (MSMAll) | ⚠️ tf 32k midthickness (Van Essen avg) | N* | `tpl-fsLR desc-MSMAll` (distinct lineage) |
| hcp-utils fsLR inflated / veryinflated / sphere (MSMAll) | ✅ tf `tpl-fsLR` 32k | R | `tpl-fsLR ... desc-MSMAll` |

**Net-new geometry (the API-unique wins):** cerebellar anatomical surfaces (SUIT + 3 registration variants), ENIGMA subcortical + composite, HippUnfold hipp/dentate, and the fsLR pial/white/flat/MSMAll surfaces that plug a real hole in templateflow's fsLR (32k ships only midthickness/inflated/veryinflated/sphere). **Redundancy geometry (outage resilience):** the neuromaps-OSF fsaverage/fsLR/MNI152/CIVET copies plus the provenance-tagged neurocore cortical surfaces of the same spaces.

**Scope boundary:** we do *not* attempt to mirror all of templateflow (it has its own S3 + DataLad redundancy). The mirror's redundancy role covers exactly the surfaces lytemaps itself serves and the neurocore spaces we incorporate.

---

## 3. Target organisation (templateflow standards, `pooch` not DataLad)

### 3.1 On-host layout (per dataset)

```
tpl-<Identifier>/
├── template_description.json     # the provenance/licence source of truth
├── LICENSE                       # full licence text (SPDX id named in descriptor)
├── tpl-<Id>_hemi-L_den-<d>_pial.surf.gii
├── tpl-<Id>_hemi-R_den-<d>_pial.surf.gii
└── ...                           # BIDS-entity filenames, one file per mesh
```

Filenames use the canonical entity grammar already defined in `lytemaps.entities` (`template`, `hemi`, `den`, `space`, `desc`, `suffix`, `label`, …) — the same grammar the templateflow adapter emits, so mirror paths and templateflow paths are interchangeable to the fetcher.

### 3.2 `template_description.json` (extends templateflow's schema)

Templateflow's descriptor already carries `Authors`, `License`, `ReferencesAndLinks`, `Species`, `Identifier`, `Curators`. We require those **plus** explicit provenance fields:

```json
{
  "Identifier": "SUIT",
  "Name": "SUIT cerebellar template surfaces",
  "Species": "Homo sapiens",
  "Authors": ["Diedrichsen, Jörn", "King, Maedbh", "Zhi, Da"],
  "Curators": ["hypercoil / lytemaps"],
  "License": "MIT",
  "LicenseFile": "LICENSE",
  "ReferencesAndLinks": [
    "https://doi.org/10.1016/j.neuroimage.2006.05.056",
    "https://doi.org/10.1371/journal.pone.0133402"
  ],
  "SourceRepository": "https://github.com/DiedrichsenLab/SUITPy",
  "SourceCommit": "<sha>",
  "RRID": null,
  "DataUseTerms": null,
  "BIDSVersion": "1.1.0",
  "den": {},
  "space": {}
}
```

New/required-by-us keys beyond templateflow: `LicenseFile`, `SourceRepository`, `SourceCommit`, `DataUseTerms` (populated for the HCP case — see §6.3). This is what "ship each dataset with its license and provenance/authors explicit" means concretely.

For the **annotation corpus** (not a template) the parallel is `annotations.json`, carrying the existing `INFO_KEYS` (`source`, `refs`, `comments`, `demographics`) promoted to required, one block per `source`.

### 3.3 The offline index (our "skel")

templateflow answers "do you have this?" offline from its skel zip. We replicate that with **two generated, in-package artefacts** under `src/lytemaps/datasets/data/`:

- **`registry.txt`** — `pooch`'s native registry: `relative/path  <hash>` per file. This is the checksum manifest `pooch.fetch` validates against.
- **`mirror_index.json`** — the entity→path index the mirror backend's `try_match` consults **offline** (no network), exactly mirroring `templateflow.api.ls`. Generated from the per-dataset descriptors + file listing.

Both are *generated* from the on-host layout by the deposit tooling (§7), never hand-edited — same discipline as templateflow regenerating its skel. The per-dataset `template_description.json` files are the source of truth; `registry.txt` + `mirror_index.json` are derived.

Checksums move **md5 → sha256** going forward. sha256 (not blake3) is deliberate: `pooch`'s registry format is `<algo>:<hexdigest>` where `<algo>` must be a `hashlib.algorithms_available` name — sha256 is stdlib, blake3 is a compiled third-party wheel `pooch` cannot verify against without a runtime dependency, which contradicts G6 (minimal deps). blake3's advantage is multicore throughput on multi-GB inputs; this workload is network-bound fetches of small-to-moderate files hashed once at download, where sha256 throughput is never the bottleneck. sha256 is also what Dataverse and Zenodo already surface in their file metadata, so `registry.txt` is populated straight from the deposit API response with no separate re-hashing pass. Legacy md5 values are retained during the transition for cache-hit continuity, then dropped (see D5).

---

## 4. Host architecture (Dataverse primary + Zenodo mirror)

### 4.1 Grouping into deposits

One **Dataverse dataset (one DOI)** per template/collection, mirrored to one **Zenodo record (one DOI)**:

- `tpl-civet`, `tpl-SUIT`, `tpl-ENIGMA`, `tpl-hippunfold`, `tpl-fsLR-mirror` (the MSMAll deltas), `xfm-regfusion`, and `annotations` (the ~124-map corpus + hypercoil colormaps as one versioned collection).

Both Dataverse and Zenodo host many files per record and expose per-file access URLs, so we keep **per-file distribution** (templateflow-style) rather than the current per-density `.tar.gz` archives. This enables partial fetch (one hemi, one surface) and makes the mirror path byte-symmetric with templateflow.

### 4.2 `pooch` wiring

`pooch` resolves `doi:` base URLs for Zenodo, figshare, **and Dataverse** natively (`DataverseRepository` / `ZenodoRepository`). So:

```python
MIRROR = pooch.create(
    path=pooch.os_cache("neuromaps"),          # keep cache key → no re-download
    base_url="doi:<DATAVERSE_DOI>/",           # primary host, resolved by pooch
    registry=_load_registry("registry.txt"),   # sha256 per file
    env="NEUROMAPS_DATA",
)
```

**Full fetch order** (the mirror is a fallback for templateflow *fetch failure*, not only index miss):

1. **templateflow** — if it indexes the resource *and* its S3 fetch succeeds, return that (primary, byte-authoritative).
2. **templateflow index-miss OR fetch failure** → fall through to the mirror. (New: `fetch.py` must catch the templateflow `fetch` exception, not just a negative `try_match`; see §5.)
3. **Dataverse** (mirror primary, `doi:<dataverse_doi>/`).
4. **Zenodo** (mirror secondary, `doi:<zenodo_doi>/`) on any Dataverse failure.
5. clear `FileNotFoundError` naming every host tried.

Steps 3–4 are a thin wrapper around `MIRROR.fetch` (one `Pooch` = one base URL, so two `Pooch` objects tried in order). This deletes all OSF URL construction: `utils._osfify_urls` and its `OSF_API`/`BASE_URL` template, the `[project, file_id]` two-element `url` scheme, and `RESTRICTED = ["grh4d"]` all go away.

**Note on redundancy semantics.** When the fallback fires for a templateflow-primary space, the mirror returns the neuromaps-lineage copy (byte-identical to what neuromaps historically served), whose sha256 is in `registry.txt`. It is *not* guaranteed byte-identical to templateflow's own curated bytes — same space/density/topology, possibly different header/rounding. For geometry this is safe; the fetcher records `source='mirror'` on the returned spec so a caller can tell a fallback occurred.

---

## 5. Code changes (module by module)

| File | Change |
| --- | --- |
| `datasets/data/osf.json` | **Retire.** Split into `annotations.json` (corpus + provenance) + generated `registry.txt` + `mirror_index.json`; per-template descriptors live under `data/mirror/tpl-*/`. |
| `datasets/utils.py` | Remove `_osfify_urls`, `OSF_API`, `BASE_URL`, `RESTRICTED`, `_disaggregate_resources`' OSF-URL logic. Replace the two `pooch.create` calls with DOI-based `MIRROR` + Zenodo-fallback wrapper. Keep `get_data_dir`, `Bunch`, `_md5_sum_file` (add `_sha256_sum_file`). `NEUROMAPS_DATA` retained as cache env (add `LYTEMAPS_DATA` as documented alias). |
| `datasets/_osf.py` | **Rename → `datasets/mirror.py`** (matches SPEC §4 module map's `osf.py` intent). Replace OSF-API traversal (`get_url`, `generate_release_json`) with descriptor+index generation (deposit-side, §7). Keep the BIDS filename parse/complete helpers. |
| `datasets/fetch.py` | **Complete the Phase-D stub + add fetch-time fallback.** `_try_osf` / `_OSFMatchResult` become a real `mirror` backend: `try_match` reads `mirror_index.json` offline; `fetch` calls the DOI-based `pooch`. Wrap the templateflow `fetch` call so an S3 exception (not just a negative `try_match`) also drops through to the mirror (§4.2). Consult the licence gate (§6.5) before returning gated resources. |
| `datasets/licenses.py` | **New.** Licence-acceptance gate: reads `RequiresAcceptance`/`License`/`DataUseTerms` from descriptors, records acceptance under the config dir, raises `LicenseAcceptanceRequired` (with the exact CLI command) for un-accepted gated datasets. |
| `cli.py` / `__main__.py` | **New.** `lytemaps <group> view-license` / `accept-license` entry points (§6.5); `console_scripts` in `pyproject.toml`. |
| `datasets/atlases.py` | `fetch_civet`/`fetch_regfusion` route to the mirror backend (per-file, not `.tar.gz`); `fetch_fsaverage`/`fetch_fslr`/`fetch_mni152` delegate to templateflow first, mirror on fetch failure. |
| `datasets/annotations.py` | Point `ANNOTATIONS_FNAMES`/registry at `annotations.json`; fetch via the mirror `pooch`. Re-enable token support only if D3 chooses Dataverse restricted-access. |
| `datasets/contributions.py` | **Remove** the Heroku `upload_annotation` path (already slated in SPEC §NG6). Replace with the deposit CLI (§7). |
| `datasets/__init__.py` | Unchanged public surface; `upload_annotation` drops from `__all__`. |
| `pyproject.toml` | `pooch` already a dep; pin `pooch >=1.7` (DOI/Dataverse support). No new runtime deps. |

Net: the fetch layer loses OSF entirely and gains a mirror backend that is a structural twin of the templateflow adapter.

---

## 6. Provenance & licensing model

### 6.1 Per-dataset, explicit, machine-readable
Every deposit ships `template_description.json` (§3.2) + a full `LICENSE` file. `template_citations()` / `template_description()` (already public) extend to read mirror descriptors, so citation info is queryable for mirror datasets exactly as for templateflow ones.

### 6.2 Licence provenance of the incoming sets
- **ENIGMA** → BSD-3-Clause (Copyright 2020 Sara Larivière). Clean for redistribution with attribution.
- **SUITPy** → MIT + acknowledgement clause. Reproduce the acknowledgement in the descriptor `Authors`/`ReferencesAndLinks`.
- **hcp-utils code** → MIT (Romuald Janik) — but see 6.3.

### 6.3 The HCP caveat — re-host behind an acceptance gate
The hcp-utils **surface meshes** (and ENIGMA's conte69 lineage) carry **HCP Open Access Data Use Terms**, *not* MIT, sourced from BALSA `pkXDZ`. **Decision: we re-host them** (templateflow already redistributes HCP-derived fsLR content, so there is clear precedent), and gate them behind explicit licence acceptance (§6.5). Concretely, their descriptors set:
- `"License": "HCP Open Access Data Use Terms"`, `"DataUseTerms": "<url>"`, `"RequiresAcceptance": true`, and reproduce the WU-Minn acknowledgement verbatim in the descriptor + `LICENSE` file.

### 6.4 Format canonicalisation
Carry **one GIfTI per mesh**. Drop ENIGMA's parallel FreeSurfer-binary / CIVET-`.obj` / VTK copies and the byte-identical `.gii`/`.surf.gii` duplicates. `lytemaps.images`/`lytemaps.civet` already convert on demand if a user needs another format.

### 6.5 Licence-acceptance gate + CLI
Any dataset whose descriptor sets `"RequiresAcceptance": true` (HCP terms; any NC-only licence) is served **only after the consumer has viewed and accepted the terms**. The point is awareness — a user must not unknowingly build on NC or use-restricted data.

- **Trigger.** `fetch.py` consults `datasets/licenses.py` before returning a gated resource. If the resource's licence group is not recorded as accepted, it raises `LicenseAcceptanceRequired`, whose message names the terms, the restriction (e.g. *non-commercial only*), and the exact command to run.
- **CLI** (new `console_scripts` entry point):
  - `lytemaps hcp view-license` → prints the licence + `DataUseTerms` + acknowledgement text pulled from the descriptor.
  - `lytemaps hcp accept-license` → records acceptance (group id, licence id, timestamp) under the config dir (`platformdirs.user_config_dir('lytemaps')/accepted-licenses.json`). After this, fetching that group no longer raises.
  - `lytemaps licenses list` → shows every gated group and its accepted/unaccepted state.
  - The noun (`hcp`) is the licence *group*, so one acceptance covers every dataset sharing those terms (all HCP-lineage surfaces), not one file at a time.
- **Non-interactive / CI.** `LYTEMAPS_ACCEPT_LICENSE=hcp` (comma-separated groups, or `all`) accepts without the interactive CLI, for headless pipelines that have vetted the terms out of band.
- **Scope.** The gate is metadata-driven, so it generalises beyond HCP: flip `RequiresAcceptance` on any future NC / use-restricted deposit and the same flow applies. Permissive datasets (BSD/MIT) never gate.

---

## 7. Deposit / ingestion tooling (replaces Heroku upload)

A small, scripted, reproducible pipeline under `tools/deposit/` (not shipped in the wheel):

1. **`stage`** — copy source meshes from a repo, rename to BIDS entities (applying the §2.3 class/labelling), strip duplicate formats, write `template_description.json` (including `RequiresAcceptance` for HCP-terms/NC sources) + `LICENSE` from a per-source provenance template.
2. **`checksum`** — compute sha256, emit `registry.txt` + `mirror_index.json`.
3. **`push-dataverse`** — create/update the Dataverse dataset via its native API (SWORD/REST), attach files + dataset-level metadata, publish → DOI.
4. **`mirror-zenodo`** — deposit the same tree to Zenodo via its REST API, publish → DOI.
5. **`verify`** — round-trip: `pooch`-fetch every file from both DOIs, re-checksum against `registry.txt`.

This is the "equivalent ingestion path" the current OSF/Heroku upload assumed — now host-agnostic and re-runnable for future datasets.

---

## 8. Migration sequencing (no data loss during OSF sunset)

> **The concrete, task-level execution plan lives in the companion `MIGRATION_IMPLEMENTATION.md`** (phase-by-phase deliverables, module skeletons, acceptance gates, dependency graph, rollback). This section is the high-level ordering it expands.

1. **Snapshot OSF first (time-critical).** Pull every file from `4mw3a` / `grh4d` / `qpjx6` with current checksums, before projects retire. This is the irreversible-on-a-clock step → do it before anything else.
2. **Stage neurocore geometry** — apply the §2.3 dedup filter; only novel meshes proceed.
3. **Reorganise** everything (OSF snapshot + novel neurocore) into `tpl-*` templateflow-layout with descriptors + LICENSE.
4. **Deposit** to Dataverse; **mirror** to Zenodo; record DOIs (§7).
5. **Generate index** — `registry.txt` + `mirror_index.json` + `annotations.json` (sha256) from the deposited layout.
6. **Rewire code** (§5); complete `fetch.py`'s mirror branch.
7. **Verify parity** — every legacy `fetch_*` returns byte-identical content from the new host; templateflow-indexed resources still come from templateflow (assert the mirror is never hit for an fsLR/fsaverage/MNI152 query).
8. **Cut over** — flip the default host to Dataverse; keep OSF as a tertiary fallback *only while it still exists*, then delete OSF references entirely.

Reversibility: steps 1–5 don't touch shipping code; the risky code change (step 6) lands behind the existing `@pytest.mark.network` tier and a parity check, and OSF stays as a fallback until step 8 removes it.

---

## 9. Testing

- **Offline tier** (every PR): `mirror_index.json` `try_match` returns correct paths; templateflow-precedence assertion (an fsLR/fsaverage/MNI152 query resolves to templateflow, not the mirror, while templateflow is reachable); **fetch-time fallback** — a simulated templateflow `fetch` exception routes to the mirror; descriptor schema validation (required Authors/License/provenance present for every dataset); **licence gate** — a gated resource raises `LicenseAcceptanceRequired` when unaccepted and resolves after a recorded acceptance / `LYTEMAPS_ACCEPT_LICENSE`.
- **Network tier** (`@pytest.mark.network`, nightly): real fetch of one file per dataset from **both** Dataverse and Zenodo; sha256 match; Zenodo-fallback exercised by forcing a Dataverse miss.
- **Parity tier** (release-candidate): each legacy `fetch_*` returns bytes identical to a pinned pre-migration snapshot.

---

## 10. Decisions

**Resolved:**
- **D1 — Dataverse installation → Harvard public Dataverse** as the primary host (Zenodo mirror).
- **D2 — HCP surfaces → re-host, behind the §6.5 acceptance gate** (`RequiresAcceptance: true`, `view-license`/`accept-license` CLI). No fetch-from-BALSA path.
- **D3 — restricted annotation (`grh4d`) → excluded** (neuromapsLab-internal-only; not migrated). Token-auth path stays removed.
- **Mirror scope → mirror everything lytemaps serves + the incorporated neurocore spaces**, templateflow-covered spaces included, as an S3-outage fallback (§2.3); templateflow stays primary while reachable.
- **D4 — space allocation naming → adopted as recommended.** `space-{SUIT,SPM,FSL,MNISymC}` for SUIT coordinate variants; `desc-MSMAll` folded into `tpl-fsLR`; `desc-enigma` for ENIGMA provenance copies; dedicated `tpl-hippunfold` and `tpl-ENIGMA` (subcortex). This is the canonical labelling the deposit `stage` step applies (§7 step 1).
- **D5 — checksum cutover → adopted as recommended.** Dual md5+sha256 in `registry.txt` for one release (cache-hit continuity for existing `NEUROMAPS_DATA` caches), then sha256-only. Hash choice rationale in §3.3.
- **D6 — long-term hash → sha256, not blake3.** `pooch`-native, zero extra dependency, host-metadata-provided; blake3's throughput advantage is irrelevant for network-bound small-file fetches (§3.3).

---

## 11. Sequenced next (post-migration sprint)

- **`lytemaps.facade` — the neuromaps-compatible API as an explicit facade.** lytemaps has now diverged from neuromaps enough that the neuromaps-shaped API should live in its own top-level namespace (`lytemaps.facade`, holding what SPEC §3.6 currently frames as `lytemaps.compat.neuromaps`), freeing the top-level `lytemaps.*` surface to grow a native API without back-compat constraint. This is a **second dev sprint after this migration lands** — it's an API-layer move that doesn't touch the host/data work here, so it's deliberately kept out of scope to avoid coupling the two. Flagged now so the migration's `datasets/__init__.py` re-exports are structured to make the later facade split clean.

---

*End of proposal.*

# Changelog

## Unreleased

### Changed

- **Data host migration (M5): OSF → Dataverse + Zenodo mirror.**
  The fetch layer now resolves lytemaps-hosted data through the
  new `lytemaps.datasets.mirror` backend, a structural twin of the
  templateflow adapter. It answers "do you have this?" offline from
  the committed in-package index (`data/mirror_index.json` +
  `data/hosts.json`, baked by `tools/deposit build-index`) and, only
  on an actual fetch, downloads each file via `pooch`'s DOI
  downloader (Dataverse first, Zenodo fallback; the >100-file
  annotations deposit resolves per file across two Zenodo shards).
  Templateflow stays the byte-authoritative primary for the spaces
  it indexes; a query the mirror serves is tagged `source='mirror'`.
- **Fetch-time fallback.** A templateflow S3 download failure (not
  only an index miss) now drops through to the mirror instead of
  surfacing to the caller.
- Legacy `fetch_civet` / `fetch_fsaverage` / `fetch_fslr` /
  `fetch_mni152` / `fetch_regfusion` / `fetch_annotation` now fetch
  individual files from the mirror rather than OSF `.tar.gz`
  bundles; return shapes are unchanged.
- `pooch` pinned to `>=1.7` (DOI downloader support).
- `data/osf.json` retired to `data/osf-legacy.json` (kept one
  release; removed at cutover, M8).

### Removed

- **`upload_annotation`** (the dead Heroku `neuromaps-web` upload
  path, SPEC §NG6) is removed from `lytemaps.datasets`. Contributing
  a new annotation is now a deposit-tooling operation
  (`tools/deposit`), not a runtime call.

### Added

- **Hypercoil RGBA colormaps** registered under
  `source='hypercoil'` for `desc='modal'` and `desc='network'`,
  in both `fsLR` (32k) and `fsaverage` (41k) spaces, both
  hemispheres. Each entry is a 4-darray GIfTI (R, G, B, A
  per vertex) tagged `colormap` to distinguish from traditional
  scalar annotations. Hosted on OSF project `qpjx6`. Fetchable
  via `fetch_annotation(source='hypercoil', desc=<d>, space=<s>,
  hemi=<h>)`. These are template-level palettes intended to be
  projected onto any downstream parcellation rather than
  experiment-derived scalar maps.

## 0.0.4 — 2026-05-11

Phase 0 patches (Python 3.14 compatibility) + Phase A/B of the
v0.1 spec (entity vocabulary, typed Spec dataclasses, templateflow-
first unified fetcher). See `SPEC.md` for the design.

### Added

- **`lytemaps.entities`** — canonical entity vocabulary
  (`template`, `atlas`, `density`, `hemi`, …) with a neuromaps-
  compatibility alias map (`den` → `density`, `res` → `resolution`,
  `space` → `template` in template-context queries). Public
  helpers: `normalise`, `validate_query`, `CANONICAL_ENTITIES`,
  `HEMI_VALUES`, `MODE_VALUES`.
- **`lytemaps.types`** — frozen dataclasses for typed fetch
  results: `Spec`, `TemplateSpec`, `SurfaceSpec`, `AtlasSpec`,
  `AnnotationSpec`, `TransformSpec`. All are `os.PathLike` (so
  `open(spec)` works); all are hashable (metadata stored as
  tuple-of-pairs with a `metadata_dict` property).
- **`lytemaps.datasets.templateflow`** — the only place lytemaps
  touches the templateflow API. `try_match()` is offline (skel-
  only); `fetch()` triggers downloads via templateflow's S3.
  `available_templates(species=...)` accepts both common names
  (`'human'`, `'macaque'`, `'mouse'`, `'rat'`, `'marmoset'`)
  and scientific names. `available_atlases(template=...)` lists
  parcellations attached to a template.
- **`lytemaps.datasets.fetch`** — the unified fetcher.
  Templateflow first, OSF second (per SPEC §7).
- **New public entry points** at `lytemaps.datasets`:
  - `fetch_template(template, suffix=, hemi=, density=, …)`
  - `fetch_surface(template, density=, hemi=, suffix='midthickness', extension='.surf.gii', …)`
  - `fetch_transform(from_template=, to_template=, mode=, …)`
  - `fetch_atlas(template=, atlas=, scale=, …)` (keyword form;
     positional `fetch_atlas('fsLR', '32k')` still works with a
     `DeprecationWarning`)
  - `available_templates(species=None)`
  - `available_atlases(template=None)`
  - `template_description(template)`
  - `template_citations(template, bibtex=False)`
- **Multi-species coverage** through templateflow:
  - Macaque cortical surfaces (NMT31Sym).
  - Rat / mouse / marmoset volumetric templates.

### Fixed (Phase 0)

- `lytemaps.datasets.utils` and `lytemaps.datasets._osf` —
  `pkg_resources.resource_filename` (deprecated in setuptools 81+,
  unavailable on Python 3.14) replaced with
  `importlib.resources.files(...)`.
- `lytemaps.stats._chk2_asarray` — inlined from the now-removed
  `scipy.stats._stats_py._chk2_asarray` private API.

### Changed

- Minimum Python version raised from 3.8 to 3.10 (modern type
  syntax: `tuple[str, ...]`, `X | None`, etc.).
- New runtime dependencies: `templateflow >=25.1.1`, `requests`
  (was implicit; now explicit).

### Notes

- The legacy `fetch_fsaverage` / `fetch_fslr` / `fetch_civet` /
  `fetch_mni152` / `fetch_annotation` / `available_annotations` /
  `available_tags` entry points are preserved verbatim. Existing
  neuromaps user code continues to work.
- The unified fetcher's OSF fallback is a stub in 0.0.4; it
  becomes real in v0.1.0 (Phase D) when the back-compat shim
  lands. Until then, OSF-only resources (CIVET surfaces, the
  annotation corpus, regfusion warps) are reachable only via
  the legacy `fetch_*` functions.
- `nitransforms`-backed resampling and Workbench-becomes-optional
  are Phase C work, also in v0.1.0.

### Tests

77 network-free + 8 network-tier tests. Run with
`pytest tests/test_entities.py tests/test_types.py
tests/test_fetch.py tests/test_templateflow_adapter.py`
(default skips `@pytest.mark.network`; set `-m network` to
include the templateflow-S3 downloads).

## 0.0.3 — 2024

Previous PyPI release. Pooch-based fork of neuromaps's
spatial-reference layer; Connectome Workbench required for
resampling.

# `lytemaps` v0.1 — Specification

**Status:** draft for review
**Audience:** library author, contributors
**Predecessor:** `lytemaps` 0.0.4-dev (a `pooch`-only fork of `neuromaps`'s spatial-reference layer)
**Companion docs:** `../hyve/SPEC.md` (downstream consumer)

---

## 0. Executive summary

`lytemaps` v0.1 evolves from "neuromaps-lite" to **a neuromaps-compatible spatial-reference API backed by the nipreps ecosystem**. Concretely:

1. **`templateflow` becomes a first-class query target.** lytemaps's fetcher tries templateflow first for any template/atlas/surface/transform that templateflow indexes; falls back on the OSF-backed neuromaps corpus for resources templateflow doesn't host (CIVET surfaces, the ~200 neuromaps brain-map annotations, the registration-fusion warps).
2. **`nitransforms` replaces ad hoc resampling where it can.** Volume resampling (today: `nilearn.image.resample_to_img`) and plain-barycentric surface-to-surface resampling (today: `wb_command` shellout) move to nitransforms. Connectome Workbench becomes an *optional* dependency, needed only for `ADAP_BARY_AREA`, `-label-resample`, and ROI-aware paths until nitransforms grows them upstream.
3. **The public API is a non-strict superset of neuromaps's spatial-reference component.** Every neuromaps function (`fetch_fsaverage`, `fetch_fslr`, `fetch_annotation`, `resample_images`, the per-pair `*_to_*` transforms, etc.) keeps its name and call signature. New entry points (`fetch_template`, `fetch_atlas`, `fetch_surface`, `fetch_transform`, …) add the templateflow surface and richer return types (typed spec objects carrying entity metadata).
4. **Coverage parity vs current neuromaps is the floor; multi-species + nipreps-curated atlases are the ceiling.** Today neuromaps ships 4 templates (CIVET, fsaverage, fsLR, MNI152) and ~200 annotations; templateflow ships 30 templates including rat (WHS, Fischer344), mouse (MouseIn-CCFv3), macaque (NMT31Sym with surfaces!), marmoset, and dozens of atlases (Schaefer2018, Lausanne2018, HCP-MMP, DiFuMo, …). v0.1 surfaces all of it under one API.

This document specifies the rewrite.

---

## 1. Goals and non-goals

### 1.1 Goals

- **G1. Non-strict superset of neuromaps's spatial-reference API.** Every `neuromaps.X` function in scope (datasets / images / transforms / resampling) is callable as `lytemaps.X` with the same signature and the same semantics. Existing neuromaps user code runs unchanged.
- **G2. Unified entity vocabulary.** A single set of entity names (`template`, `atlas`, `desc`, `hemi`, `density`, `resolution`, `suffix`, `extension`, `cohort`, `label`, `scale`, `segmentation`, `space`, …) used at the lytemaps surface. Each entity has well-defined aliases (`den=` ↔ `density=`, `res=` ↔ `resolution=`) honoured for back-compat. Internally, queries are translated to templateflow or OSF-backed paths.
- **G3. templateflow-first fetching.** A query for a resource templateflow indexes goes to templateflow's S3 (no extra OSF roundtrips, no duplicate caching). Templateflow's skel index lets lytemaps know what templateflow covers without touching the network.
- **G4. nitransforms as the resampling kernel.** Volume resampling and plain-barycentric surface resampling use nitransforms primitives. The Connectome Workbench dependency is *optional* and only activated for resampling modes nitransforms doesn't yet support.
- **G5. Multi-species coverage.** Macaque cortical surfaces (NMT31Sym), rat/mouse volumetric templates, marmoset templates — all queryable via the same fetcher surface as human templates.
- **G6. Typed spec objects.** A lytemaps query returns either a path (back-compat) or a typed `TemplateSpec`/`AtlasSpec`/`AnnotationSpec`/`SurfaceSpec`/`TransformSpec` dataclass that carries the entity tuple, source provenance, and citation hints. Existing `Bunch`-returning calls keep working.
- **G7. No nilearn / sklearn runtime dependencies.** Volume resampling moves off `nilearn.image`. Statistical helpers move off `sklearn.utils.check_random_state` (use `numpy.random.Generator`).
- **G8. Backward compatibility shims.** A `lytemaps.compat.neuromaps` namespace re-exports everything under neuromaps's exact path layout, so a user who pinned to `from neuromaps.datasets import fetch_annotation` can do `from lytemaps.compat.neuromaps.datasets import fetch_annotation` as a drop-in.

### 1.2 Non-goals

- **NG1. No null-models, no statistical permutation tests.** Spin-based nulls, hungarian, baum, etc. stay out of scope. The unused `nulls/` directory is deleted in v0.1.
- **NG2. No `Parcellater` class.** Atlas-application is a downstream concern (it's nilearn-flavoured in neuromaps). lytemaps returns label files; the caller applies them.
- **NG3. No `plot_*` functions.** Plotting belongs in hyve.
- **NG4. No bundled non-Python tools.** Connectome Workbench is optional; if absent, lytemaps falls back to nitransforms for paths it supports and raises a clear error pointing at `wb_command` for paths it doesn't.
- **NG5. No transformations between non-templateflow / non-neuromaps spaces.** v0.1 is about *finding* + *resampling-between* spatial references; new template construction or custom registration is out of scope.
- **NG6. No upload / contribution workflow.** The current `contributions.py` (Heroku-backed annotation upload) is deprecated and removed in v0.1. Contributing new resources goes through templateflow's own contribution process or a manual OSF deposit + JSON-registry PR to lytemaps.

---

## 2. Architectural decisions

A handful of upfront design calls that shape the rest of the spec.

### 2.1 Two-tier backend

lytemaps fetchers consult, in order:

1. **templateflow's index** (`templateflow.api.ls(...)` on the skel) for resources matching the query.
2. **lytemaps's OSF-backed corpus** (the current `osf.json` registry, trimmed of templateflow-superseded entries) for the rest.

A unified fetcher in `lytemaps/datasets/fetch.py` runs both and merges results, preferring templateflow when an entity tuple is satisfiable from both sides (templateflow's bytes are versioned and DOI'd; lytemaps's OSF corpus is a fallback for neuromaps-only content).

A single in-process cache (`platformdirs.user_cache_dir('lytemaps')`) holds both — but templateflow files live under `$TEMPLATEFLOW_HOME` (or its default) so existing templateflow caches are reused.

### 2.2 Entity vocabulary

lytemaps's canonical entity names (mostly aligned with templateflow's filename grammar, with neuromaps aliases):

| Canonical    | neuromaps alias | templateflow filename | Notes                                    |
| ------------ | --------------- | --------------------- | ---------------------------------------- |
| `template`   | `space` (in annotation context) | `tpl-` | Template ID (e.g. `fsLR`, `MNI152NLin2009cAsym`, `NMT31Sym`) |
| `atlas`      | n/a             | `atlas-`              | Parcellation/atlas name (Schaefer2018, …) |
| `cohort`     | n/a             | `cohort-`             | Developmental cohort index               |
| `density`    | `den`           | `den-`                | Surface vertex density (32k, 164k, …)    |
| `resolution` | `res`           | `res-`                | Volume voxel size (`1`, `2`, …)          |
| `hemi`       | `hemi`          | `hemi-`               | `L` / `R`                                |
| `desc`       | `desc`          | `desc-`               | Free-form descriptor                     |
| `suffix`     | (positional)    | trailing token        | `T1w`, `pial`, `dseg`, `xfm`, …          |
| `extension`  | n/a             | trailing              | `.nii.gz`, `.surf.gii`, `.label.gii`, …  |
| `label`      | n/a             | `label-`              | Tissue/region label                      |
| `scale`      | n/a             | `scale-`              | Schaefer / Lausanne scale                |
| `segmentation` | n/a           | `seg-`                | Atlas variant (`7n`, `17n`, `aparc`)     |
| `source`     | `source`        | n/a                   | Annotation provenance (neuromaps-only)   |
| `tags`       | `tags`          | n/a                   | Annotation tags (neuromaps-only)         |

The aliases (`den`, `res`, `source`, `tags`) work everywhere lytemaps takes a query. Internally everything normalises to the canonical name before routing.

### 2.3 Return types

Two parallel return modes, controlled by `as_spec` kwarg:

```python
# Default — returns Path or list[Path], matching templateflow + neuromaps today.
mesh = lytemaps.fetch_surface(template='fsLR', density='32k', hemi='L', suffix='midthickness')
# mesh: Path

# Opt-in — returns a typed spec dataclass with entity metadata + provenance.
mesh = lytemaps.fetch_surface(..., as_spec=True)
# mesh: SurfaceSpec(template='fsLR', density='32k', hemi='L', suffix='midthickness',
#                   path=Path(...), source='templateflow', citation=[...])
```

The `Bunch` returned by `fetch_fsaverage`/`fetch_fslr`/`fetch_civet`/`fetch_mni152` is preserved for back-compat (dict subclass), but `Bunch.spec` returns a `TemplateSpec` if the caller wants one.

Specs live in `lytemaps/types.py` as frozen dataclasses; conversion is one-way (spec → path is `spec.path`).

### 2.4 nitransforms as the resampling kernel

The current `transforms.py` and `resampling.py` are reorganised around nitransforms:

- `lytemaps.resampling.resample_volume(image, transform, reference, *, order=1, ...)` → wraps `nitransforms.apply` with sensible defaults.
- `lytemaps.resampling.resample_surface_metric(metric, src_sphere, trg_sphere, *, method='barycentric')` → wraps `nitransforms.surface.SurfaceResampler`.
- `lytemaps.resampling.resample_volume_to_surface(volume, surface_coords, *, sample_method='trilinear')` → uses nitransforms' point-sampling path; ribbon-constrained mode falls through to `wb_command`.
- `lytemaps.resampling.resample_surface_label(...)` → tries nitransforms (NotImplementedError today), falls back to `wb_command -label-resample`; raises a clear error pointing to the optional dep if wb_command isn't found.

Existing high-level `resample_images(src, trg, src_space, trg_space, ...)` orchestrator stays — it just delegates to the new kernels under the hood.

### 2.5 Workbench is optional

`lytemaps` declares `connectome-workbench` as an optional extra (`pip install lytemaps[workbench]` for the documentation; the binary itself is not on PyPI). Functions that need it raise `WorkbenchRequired` with an actionable message:

```
WorkbenchRequired: 'ADAP_BARY_AREA' resampling requires Connectome Workbench;
no `wb_command` found on PATH. Either install Workbench and ensure it is on
PATH, or use method='barycentric' (uses nitransforms; no external binaries).
```

A `lytemaps.workbench.available` helper returns `bool` so callers can branch.

---

## 3. Public API surface

A non-strict superset of `neuromaps`'s spatial-reference layer.

### 3.1 Datasets

```python
# --- neuromaps-compatible, preserved verbatim ------------------------------

lytemaps.datasets.fetch_fsaverage(density='41k', data_dir=None, verbose=1) -> Bunch
lytemaps.datasets.fetch_fslr(density='32k', data_dir=None, verbose=1) -> Bunch
lytemaps.datasets.fetch_civet(density='41k', data_dir=None, verbose=1) -> Bunch
lytemaps.datasets.fetch_mni152(density='1mm', data_dir=None, verbose=1) -> Bunch
lytemaps.datasets.fetch_atlas(atlas, density, data_dir=None, verbose=1) -> Bunch
lytemaps.datasets.fetch_all_atlases(data_dir=None, verbose=1) -> dict
lytemaps.datasets.fetch_regfusion(atlas, data_dir=None, verbose=1) -> Bunch
lytemaps.datasets.fetch_annotation(*, source=None, desc=None, space=None,
                                    den=None, res=None, hemi=None, tags=None,
                                    format=None, return_single=True,
                                    token=None, data_dir=None, verbose=1)
                                    -> Path | tuple[Path, Path] | dict
lytemaps.datasets.available_annotations(*, source=None, desc=None, space=None,
                                         den=None, res=None, hemi=None,
                                         tags=None, format=None,
                                         return_restricted=False) -> list[tuple]
lytemaps.datasets.available_tags(return_restricted=False) -> list[str]
lytemaps.datasets.describe_annotations(annots, format='plaintext') -> str | DataFrame
lytemaps.datasets.get_atlas_dir(atlas, data_dir=None) -> Path

# Constants
lytemaps.datasets.DENSITIES = {'civet': [...], 'fsaverage': [...], 'fsLR': [...], 'MNI152': [...]}
lytemaps.datasets.ALIAS     = {...}

# --- New v0.1 entry points -------------------------------------------------

# A unified template fetcher: returns surface meshes, volumes, masks, or
# probsegs depending on `suffix`. Routes to templateflow first, falls back
# to lytemaps's OSF corpus for civet/etc.
lytemaps.datasets.fetch_template(template, *, suffix=None, hemi=None,
                                  density=None, resolution=None, desc=None,
                                  cohort=None, label=None, extension=None,
                                  data_dir=None, as_spec=False, verbose=1)
                                  -> Path | list[Path] | TemplateSpec | list[TemplateSpec]

# A surface-specific fetcher with sensible defaults (suffix=midthickness,
# extension=.surf.gii). The canonical entry for hyve-neuro.
lytemaps.datasets.fetch_surface(template, *, density=None, hemi=None,
                                 suffix='midthickness', extension='.surf.gii',
                                 cohort=None, data_dir=None, as_spec=False,
                                 verbose=1) -> Path | SurfaceSpec

# Atlas fetcher with full templateflow grammar.
lytemaps.datasets.fetch_atlas_v2(template, atlas, *, scale=None, segmentation=None,
                                  desc=None, hemi=None, density=None,
                                  resolution=None, extension=None,
                                  data_dir=None, as_spec=False, verbose=1)
                                  -> Path | list[Path] | AtlasSpec | list[AtlasSpec]

# Transform fetcher for templateflow's `from-...to-...mode-..._xfm` files.
lytemaps.datasets.fetch_transform(from_template, to_template, *, mode='image',
                                   suffix='xfm', extension=None, data_dir=None,
                                   as_spec=False, verbose=1)
                                   -> Path | TransformSpec

# Catalog introspection
lytemaps.datasets.available_templates(species=None) -> list[str]
lytemaps.datasets.available_atlases(template=None) -> list[str]
lytemaps.datasets.template_description(template) -> dict   # mirrors templateflow.api.get_metadata
lytemaps.datasets.template_citations(template, bibtex=False) -> list[str]
```

The original `fetch_atlas(atlas, density)` is preserved because it's the neuromaps idiom; `fetch_atlas_v2` adds the templateflow grammar. The naming is awkward — see Open Question §11.1.

### 3.2 Images (verbatim from neuromaps, no nilearn use)

```python
lytemaps.images.load_nifti(img) -> Nifti1Image
lytemaps.images.load_gifti(img) -> GiftiImage
lytemaps.images.load_data(data) -> ndarray
lytemaps.images.construct_surf_gii(vert, tri) -> GiftiImage
lytemaps.images.construct_shape_gii(data, names=None, intent=..., labels=None) -> GiftiImage
lytemaps.images.fix_coordsys(fn, val=3) -> Path
lytemaps.images.obj_to_gifti(obj, fn=None) -> Path
lytemaps.images.fssurf_to_gifti(surf, fn=None) -> Path
lytemaps.images.fsmorph_to_gifti(morph, fn=None, modifier=None) -> Path
lytemaps.images.annot_to_gifti(parcellation, background=None) -> tuple[GiftiImage, GiftiImage]
lytemaps.images.dlabel_to_gifti(parcellation) -> tuple[GiftiImage, GiftiImage]
lytemaps.images.relabel_gifti(parcellation, background=None, offset=None) -> tuple[GiftiImage, GiftiImage]
lytemaps.images.minc_to_nifti(img, fn=None) -> Nifti1Image | Path
lytemaps.images.vertex_areas(surface) -> ndarray
lytemaps.images.average_surfaces(*surfs) -> GiftiImage
lytemaps.images.interp_surface(data, src, trg, method='nearest') -> ndarray
```

### 3.3 Transforms (preserved names, nitransforms-backed where possible)

```python
# All of these have the same call signatures as neuromaps.transforms.*
# but their backends route through lytemaps.resampling under the hood.
lytemaps.transforms.mni152_to_civet(img, target_density='41k', method='linear')
lytemaps.transforms.mni152_to_fsaverage(img, target_density='41k', method='linear')
lytemaps.transforms.mni152_to_fslr(img, target_density='32k', method='linear')
lytemaps.transforms.mni152_to_mni152(img, target_resolution='2mm', method='linear')
lytemaps.transforms.civet_to_fslr(data, target_density='32k', hemi=None, method='linear')
lytemaps.transforms.fslr_to_civet(data, target_density='41k', hemi=None, method='linear')
lytemaps.transforms.civet_to_fsaverage(data, target_density='41k', hemi=None, method='linear')
lytemaps.transforms.fsaverage_to_civet(data, target_density='41k', hemi=None, method='linear')
lytemaps.transforms.fslr_to_fsaverage(data, target_density='41k', hemi=None, method='linear')
lytemaps.transforms.fsaverage_to_fslr(data, target_density='32k', hemi=None, method='linear')
lytemaps.transforms.civet_to_civet(data, target_density='41k', hemi=None, method='linear')
lytemaps.transforms.fslr_to_fslr(data, target_density='32k', hemi=None, method='linear')
lytemaps.transforms.fsaverage_to_fsaverage(data, target_density='41k', hemi=None, method='linear')
```

### 3.4 Resampling — orchestration + new kernels

```python
# neuromaps-compatible orchestrator (preserved verbatim)
lytemaps.resampling.resample_images(src, trg, src_space, trg_space, *,
                                     method='linear', hemi=None,
                                     resampling='downsample_only',
                                     alt_spec=None)
                                     -> tuple

# Lower-level kernels — new in v0.1, backed by nitransforms.
lytemaps.resampling.resample_volume(image, transform=None, reference=None, *,
                                     order=1, mode='constant', cval=0.0,
                                     output_dtype=None) -> Nifti1Image | ndarray
lytemaps.resampling.resample_surface_metric(metric, src_sphere, trg_sphere, *,
                                             method='barycentric',
                                             current_roi=None,
                                             area_metrics=None)
                                             -> GiftiImage
lytemaps.resampling.resample_surface_label(label, src_sphere, trg_sphere, *,
                                            method='nearest',
                                            current_roi=None)
                                            -> GiftiImage
lytemaps.resampling.resample_volume_to_surface(volume, surface, *,
                                                ribbon=None,
                                                sample_method='trilinear')
                                                -> GiftiImage
```

Three preserved orchestration strategies (`downsample_only`, `transform_to_src`, `transform_to_trg`, `transform_to_alt`, `mni_transform`) are kept verbatim.

### 3.5 Workbench compat layer

```python
lytemaps.workbench.available -> bool                      # detects wb_command on PATH
lytemaps.workbench.WorkbenchRequired                      # exception class
lytemaps.workbench.run(cmd: list[str]) -> CompletedProcess  # internal use
```

### 3.6 Other namespaces

- `lytemaps.points` — mesh geometry helpers (vertex areas, triangle ops). Verbatim port.
- `lytemaps.caret` — read-only CARET file I/O. Verbatim port.
- `lytemaps.civet` — `.obj` mesh + surface-map readers. Verbatim port; the FIXME at `civet.py:17` is addressed in v0.1.
- `lytemaps.stats` — `compare_images`, `efficient_pearsonr`, `permtest_metric`. RNG seeding moves from `sklearn.utils.check_random_state` to `numpy.random.default_rng`; `_chk2_asarray` stays vendored (was the Phase 0 fix).
- `lytemaps.compat.neuromaps` — re-exports under neuromaps's exact path. `from lytemaps.compat.neuromaps.datasets import fetch_annotation` works exactly like the neuromaps original.

---

## 4. Module map (target)

```
src/lytemaps/
├── __init__.py             # Public re-exports
├── types.py                # TemplateSpec, AtlasSpec, AnnotationSpec,
│                           #   SurfaceSpec, TransformSpec
├── entities.py             # The canonical entity vocabulary;
│                           #   alias maps; query normalisation
├── workbench.py            # Optional wb_command dependency layer
├── images.py               # Verbatim port (no nilearn)
├── caret.py                # Verbatim port
├── civet.py                # Verbatim port (FIXME fixed)
├── points.py               # Verbatim port
├── utils.py                # tmpname, run, FreeSurfer helpers (BSD-licensed)
├── stats.py                # compare_images etc. (no sklearn)
│
├── resampling/
│   ├── __init__.py         # Public surface
│   ├── volume.py           # resample_volume (nitransforms)
│   ├── surface.py          # resample_surface_metric / _label (nitransforms + wb fallback)
│   ├── vol_to_surf.py      # regfusion-based volume-to-surface
│   └── orchestrate.py      # resample_images dispatcher
│
├── transforms/
│   ├── __init__.py         # Public per-pair *_to_* functions
│   ├── mni.py              # mni152_to_*
│   └── surface.py          # *_to_* surface-to-surface
│
├── datasets/
│   ├── __init__.py         # Public re-exports
│   ├── fetch.py            # Unified fetcher: templateflow first, OSF fallback
│   ├── templateflow.py     # templateflow.api adapter (entity translation)
│   ├── osf.py              # Renamed from _osf.py; OSF backend cleanup
│   ├── catalog.py          # available_templates, available_atlases, etc.
│   ├── atlases.py          # Legacy neuromaps-compatible fetchers (delegate to fetch.py)
│   ├── annotations.py      # Annotation-specific querying (delegate to fetch.py)
│   ├── utils.py            # get_data_dir, MD5 helpers, Bunch
│   └── data/
│       ├── osf.json        # Trimmed registry — only neuromaps-only content
│       └── meta.json       # Annotation provenance (untouched)
│
└── compat/
    └── neuromaps/          # Drop-in re-exports under neuromaps path layout
        ├── __init__.py
        ├── datasets/__init__.py
        ├── transforms.py
        ├── resampling.py
        └── images.py
```

LOC budget: ~5-6 KLOC target (current ~4.5 KLOC + ~1 KLOC for templateflow adapter + types + cleanup). The `nulls/` directory is **removed**.

---

## 5. Implementation phases

Five phases. The sequence is chosen so each phase produces a usable, testable artifact and can be reviewed independently.

### 5.1 Phase A — Entity vocabulary + types (1 wk)

**Goal:** Lock in the surface every other phase depends on.

- `lytemaps/entities.py` — canonical entity vocabulary, alias map, query-normalisation helpers, validation (which entities are required for which fetch types).
- `lytemaps/types.py` — frozen dataclasses for `TemplateSpec`, `AtlasSpec`, `AnnotationSpec`, `SurfaceSpec`, `TransformSpec`. Each carries entity tuple + path + source provenance + citation hints.
- Tests for entity normalisation: every neuromaps alias resolves to the canonical name; invalid combos raise.

**Acceptance:** `lytemaps.entities.normalise(template='fsLR', den='32k')` returns `{'template': 'fsLR', 'density': '32k'}` (the `den`→`density` rewrite).

### 5.2 Phase B — templateflow adapter + unified fetcher (1.5 wk)

**Goal:** Route a query through templateflow when it can answer.

- `lytemaps/datasets/templateflow.py` — translates lytemaps entity queries into templateflow's keyword surface and reshapes the return.
- `lytemaps/datasets/fetch.py` — the unified fetcher: tries templateflow first (via the skel index, no network), falls back to OSF for unindexed content, merges results.
- New public functions: `fetch_template`, `fetch_surface`, `fetch_atlas_v2`, `fetch_transform`, `available_templates`, `available_atlases`, `template_description`, `template_citations`.
- Tests: a query for `fsLR, den-32k, hemi-L, midthickness` returns the templateflow path; a query for `civet, den-41k, midthickness` returns the OSF path; mixed-source queries don't double-fetch.

**Acceptance:** `lytemaps.datasets.fetch_surface(template='fsLR', density='32k', hemi='L')` returns a `Path` from templateflow's cache. The same call with `template='civet'` returns a `Path` from lytemaps's OSF cache.

### 5.3 Phase C — nitransforms-backed resampling (1.5 wk)

**Goal:** Drop nilearn and (optionally) Workbench from the most common paths.

- `lytemaps/resampling/volume.py` — `resample_volume` over `nitransforms.apply`.
- `lytemaps/resampling/surface.py` — `resample_surface_metric` with `method='barycentric'` over `nitransforms.surface.SurfaceResampler`; `method='adap_bary_area'` and `method='label'` route to `wb_command` via `lytemaps.workbench`.
- `lytemaps/resampling/vol_to_surf.py` — keeps the regfusion-based MNI↔surface path (nitransforms doesn't have an equivalent); inner sampling uses `nitransforms.apply(Affine(eye), volume, reference=pointset)` instead of `scipy.interpolate.interpn`.
- `lytemaps/workbench.py` — detection, optional-dependency error class, `run()` wrapper.
- All v1 `transforms.py` per-pair `*_to_*` functions kept with their signatures; bodies route through the new kernels.

**Acceptance:** The current `transforms.py` test suite's xfails reduce by ~50% (everything that doesn't need ADAP_BARY_AREA or label-resample). Workbench-required tests xfail with `WorkbenchRequired` instead of an unrelated subprocess error.

### 5.4 Phase D — neuromaps compat shim + annotation/atlas backward compat (1 wk)

**Goal:** Existing neuromaps user code works against lytemaps unchanged.

- `lytemaps/compat/neuromaps/` — re-exports at `lytemaps.compat.neuromaps.datasets.X` etc. matching neuromaps's exact layout.
- The `fetch_atlas`/`fetch_atlas_v2` collision (see §11.1) gets resolved.
- `Bunch` returns are preserved by `fetch_fsaverage`/`fetch_fslr`/`fetch_civet`/`fetch_mni152`; their bodies delegate to `fetch_surface` etc. under the hood. `Bunch.spec` returns a `TemplateSpec` for callers who want richer metadata.
- `osf.json` is trimmed of templateflow-superseded entries (`fsLR`, `fsaverage`, `MNI152` templates move out; CIVET, regfusion, and the ~200 annotations stay).

**Acceptance:** A user who pinned to `from neuromaps.datasets import fetch_annotation` can replace with `from lytemaps.compat.neuromaps.datasets import fetch_annotation` and their code runs unchanged.

### 5.5 Phase E — cleanup + multi-species docs + release (0.5 wk)

**Goal:** Ship.

- Remove `nulls/` (dead code), `contributions.py` (Heroku upload), the unused `Bunch.deprecated_keys` mechanism.
- Declare `requests` and `templateflow` as core deps; `connectome-workbench` as an extras-only documentation note.
- Add multi-species coverage examples to the README (macaque NMT31Sym surfaces, rat WHS volumes).
- v0.1.0 release.

**Notional total:** 5.5 weeks for the rewrite.

---

## 6. Compatibility matrix

What of neuromaps's spatial-reference API survives unchanged vs. what gains a v2:

| neuromaps function                  | lytemaps v0.1 status                                                                |
| ----------------------------------- | ----------------------------------------------------------------------------------- |
| `datasets.fetch_fsaverage`          | preserved; delegates to `fetch_surface` under the hood                              |
| `datasets.fetch_fslr`               | preserved; delegates to templateflow                                                |
| `datasets.fetch_civet`              | preserved; falls back on OSF (templateflow doesn't host CIVET)                      |
| `datasets.fetch_mni152`             | preserved; delegates to templateflow (`MNI152NLin6Asym`)                            |
| `datasets.fetch_atlas`              | preserved; signature is `(atlas, density)` for the 4 historical atlases             |
| `datasets.fetch_all_atlases`        | preserved                                                                           |
| `datasets.fetch_regfusion`          | preserved; OSF-only                                                                 |
| `datasets.fetch_annotation`         | preserved; signature unchanged                                                       |
| `datasets.available_annotations`    | preserved                                                                           |
| `datasets.available_tags`           | preserved                                                                           |
| `datasets.describe_annotations`     | preserved                                                                           |
| `datasets.get_atlas_dir`            | preserved                                                                           |
| `transforms.mni152_to_*`            | preserved name; nitransforms-backed body; ADAP_BARY_AREA path falls through to wb_command |
| `transforms.*_to_*` (surface)       | preserved name; nitransforms-backed for `method='barycentric'`; wb_command for `label`/`adap_bary_area` |
| `resampling.resample_images`        | preserved                                                                           |
| `resampling.downsample_only` etc.   | preserved                                                                           |
| `images.*`                          | preserved (no nilearn)                                                              |
| `caret.*`, `civet.*`, `points.*`    | preserved                                                                           |
| `stats.compare_images`              | preserved; RNG sources switch to `numpy.random.Generator`                           |
| `parcellate.Parcellater`            | **dropped** (nilearn-dependent)                                                     |
| `plotting.plot_surf_template`       | **dropped** (nilearn-dependent)                                                     |
| `nulls.*`                           | **dropped** (out of scope)                                                          |

**One breaking change to neuromaps's API:** `stats.compare_images` uses `numpy.random.default_rng(seed)` instead of `sklearn.utils.check_random_state(seed)`. The seed semantics are identical for integer inputs; if a caller passes a `np.random.RandomState` it'll need updating to `np.random.Generator`. This is documented in the release notes; we don't ship a shim.

---

## 7. Backend routing rules

Concrete rules for which backend the unified fetcher consults:

1. **Template-first queries.** If the query carries `template=` and templateflow's skel knows about that template, the query goes to templateflow. If templateflow doesn't have the requested `(suffix, density, hemi, …)` combination, fall back to OSF. If OSF also doesn't have it, raise.
2. **Atlas queries.** Same as templates — try templateflow with `(template, atlas, scale, segmentation, desc)`, fall back to OSF for atlases templateflow doesn't index.
3. **Annotation queries** (`source=` is the discriminator). Route directly to OSF. templateflow doesn't host the neuromaps annotation corpus; v0.1 keeps it on OSF.
4. **Transform queries** (`from-...to-...mode-...xfm`). Route directly to templateflow. lytemaps doesn't host its own warps; the OSF regfusion files are an exception and are special-cased for the `mni152_to_*` paths.
5. **Mixed queries** (e.g. `fetch_all_atlases()`). The unified fetcher walks both backends and returns merged results, prefixed by source provenance.

The unified fetcher's pseudocode is:

```python
def fetch(query: dict) -> Path | list[Path]:
    q = entities.normalise(query)
    tf_match = templateflow_adapter.try_match(q)
    if tf_match.found:
        return templateflow_adapter.fetch(q)
    osf_match = osf_backend.try_match(q)
    if osf_match.found:
        return osf_backend.fetch(q)
    raise FileNotFoundError(...)
```

`try_match` is offline (consults the templateflow skel + the OSF registry JSON); only `fetch` touches the network.

---

## 8. Testing strategy

The existing test suite has 78 xfail/skip markers, mostly because Workbench isn't installed in CI. The v0.1 rewrite changes this picture:

- **Pure-Python tests** (entity normalisation, types, OSF JSON parsing, templateflow adapter): no external deps, run in <5s.
- **Templateflow-integration tests**: use the templateflow skel (zero-byte placeholders) to test the matching/routing logic without S3 traffic. Real downloads are gated by a `@pytest.mark.network` marker.
- **Resampling tests**:
  - `nitransforms`-backed paths: real tests with small fixture data.
  - `wb_command`-backed paths: `pytest.mark.workbench`, skipped if `wb_command` not found.
  - regfusion: real tests against tiny fixture volumes + spheres.
- **Statistical tests**: real, deterministic with seeded `numpy.random.Generator`.

Target: bring the xfail/skip count from 78 down to <20 (the ones that genuinely need Workbench).

---

## 9. Multi-species support

A v0.1 highlight: lytemaps becomes the first library to ship a unified API for human + non-human spatial references. Concretely, the same `fetch_surface` / `fetch_template` / `fetch_atlas` calls work for:

| Species   | Templates                                  | Surfaces?              | Atlases                         |
| --------- | ------------------------------------------ | ---------------------- | ------------------------------- |
| Human     | MNI152* (8 variants), fsLR, fsaverage, onavg, CIVET, MNIInfant, MNIPediatricAsym, UNCInfant, dhcp{A,S}ym{Vol}, OASIS30ANTs, NKI, PNC, SUIT (cerebellum), MNI305, MNIColin27 | yes (fsLR, fsaverage, onavg, dhcp, CIVET) | Schaefer2018, Lausanne2018, HCP, DiFuMo, Yeo2011, Buckner2011, AAL, HOCPA(L), Brainnetome, Glasser, … (~25 atlases) |
| Macaque   | NMT31Sym                                   | **yes** (pial/white/midthickness × hemi) | CHARM, SARM, D99               |
| Marmoset  | VALiDATe29                                 | no                     | VALiDATe                        |
| Rat       | WHS, Fischer344                            | no                     | WHS-v3, v4                      |
| Mouse     | MouseIn                                    | no                     | CCFv3 (Allen)                   |

For the hyve cortical-surface use case, the practical additions are **fsLR/fsaverage at all densities via templateflow** (replacing OSF fetches) and **macaque cortical surfaces via NMT31Sym** (new capability that motivates one of hyve's scientific-partner priorities, multi-species visualisation).

---

## 10. Migration / compatibility

The current `lytemaps 0.0.4.dev0` (the patched-but-not-released version Phase 0 produced) sits between PyPI's `0.0.3` and the target `0.1.0`. The transition:

1. **v0.0.4** — PyPI release of the Phase 0 patches (`pkg_resources` removal, `_chk2_asarray` vendoring). No API change. *Strongly recommend doing this first* so users on Python 3.14 have a working install.
2. **v0.1.0** — this rewrite. Five-phase plan above. No API removals; only additions and internal rewiring.
3. **v0.2.0** (eventual) — once `nitransforms` upstream adds ADAP_BARY_AREA / label-resample / ribbon-constrained, drop the Workbench fallback. Until then, Workbench remains the documented optional dep for those modes.

Deprecation calendar:
- `lytemaps.nulls` — already unused; removed in v0.1.0.
- `lytemaps.datasets.upload_annotation` — removed in v0.1.0 (Heroku service is dead).
- `Bunch.deprecated_keys` — removed in v0.1.0 (unused internally and externally).

---

## 11. Resolved decisions

The author has signed off on every recommendation below as the path forward. Headings preserve the original framing; **Decision:** lines record the chosen path.

### 11.1 `fetch_atlas` naming collision

neuromaps's `fetch_atlas(atlas, density)` signature treats "atlas" as one of the 4 surface templates (CIVET/fsaverage/fsLR/MNI152), not as a parcellation. templateflow uses `atlas=` for the parcellation entity. We have:

```python
# neuromaps idiom — for a surface template
lytemaps.datasets.fetch_atlas(atlas='fsLR', density='32k')

# templateflow idiom — for a parcellation attached to a template
lytemaps.datasets.fetch_atlas(template='fsLR', atlas='Schaefer2018', scale=400)
```

The spec calls the v2 form `fetch_atlas_v2`, which is ugly.

**Decision (accepted):** `fetch_template` becomes the canonical entry for the neuromaps "fetch the surface template" idiom. `fetch_atlas` v0.1 keeps the legacy positional signature `(atlas, density)` for back-compat but emits a `DeprecationWarning` when called positionally; the keyword form `fetch_atlas(template=, atlas=, scale=, segmentation=)` becomes the templateflow-flavour primary call. In v0.2.0 the legacy positional signature is removed.

### 11.2 Cache layout

Should templateflow files live under `$TEMPLATEFLOW_HOME` (templateflow's own cache, reusing existing installations) or under `$LYTEMAPS_DATA` (unified lytemaps cache)?

**Decision (accepted):** templateflow files stay under `$TEMPLATEFLOW_HOME` (reuse existing caches; templateflow's lazy skel is the magic that makes this fast). OSF-only resources stay under `$NEUROMAPS_DATA` for back-compat (existing neuromaps users have data there). No new `$LYTEMAPS_DATA` env var is introduced.

### 11.3 What about templateflow-style `from-...to-...mode-...xfm` files?

templateflow ships precomputed transforms between many template pairs. Should lytemaps's `mni152_to_*` use these (where available) instead of the regfusion-fusion approach inherited from neuromaps?

**Decision (accepted):** v0.1 keeps the regfusion approach for `mni152_to_*` (templateflow xfm files don't directly produce volume-to-surface output; the regfusion fusion approach is required). v0.2 evaluates whether `nitransforms.apply(template_xfm, volume, reference=surface_pointset)` can replicate regfusion semantics. **Deferred** to v0.2.

### 11.4 Annotation registry — keep on OSF or migrate?

The ~200 neuromaps annotations live on OSF. templateflow doesn't host them and the contribution path would be slow.

**Decision (accepted):** OSF for v0.1. Migration of select annotations to Zenodo (more permanent, DOI'd) is a v0.2 candidate. The `osf.json` registry stays as the canonical neuromaps-corpus index.

### 11.5 Should lytemaps expose templateflow's transform files directly?

`fetch_transform(from_template='MNI152NLin6Asym', to_template='MNI152NLin2009cAsym', mode='image')` is a clean lytemaps API for accessing templateflow's xfm files. Some users will want raw `.h5` warps for their own pipelines, not just to drive lytemaps's resampling.

**Decision (accepted):** yes — `fetch_transform` ships in v0.1.0 as documented in §3.1. Returns a `Path` (default) or `TransformSpec` (with `as_spec=True`). Users can `nitransforms.load(spec.path)` themselves.

### 11.6 BIDS-pyBIDS dependency

templateflow's adapter pulls in `bids` (pyBIDS) for layout indexing. That's a non-trivial dep (pulls in `pandas`, `formulaic`, etc.). Acceptable for a fetch-layer library, but should be optional?

**Decision (accepted):** `bids`/pyBIDS is a required core dependency in v0.1. The templateflow integration is the headline feature; making it optional would mean two import paths for downstream users. The transitive `pandas` + `formulaic` cost is acceptable.

### 11.7 Tests requiring real network access

The full integration suite needs to download real templates from templateflow's S3 + OSF. CI cost concerns.

**Decision (accepted):** three-tier test stratification — `local` (no network; templateflow skel only; runs on every PR), `ci-network` (downloads real bytes; runs nightly + on release-candidate PRs), and `slow` (full resampling tests with real meshes; runs nightly only). Achieved via `pytest.mark.network` and `pytest.mark.slow` markers; the default pytest invocation runs only the local tier.

---

## 12. Out of scope for v0.1, candidate for v0.2+

- **GPU resampling via the Python Array API.** nitransforms is numpy-bound; a backend-agnostic path would let users resample on cupy/jax. Matches the cross-cutting concern flagged in `../hyve/IMPLEMENTATION.md` §17.05.
- **CIfTI dscalar/dlabel resampling.** Neither nitransforms nor lytemaps currently handles this; users go through manual decomposition. Worth tackling once nitransforms ships its planned CIfTI support.
- **Custom-template registration.** Building new templates from raw scans is a fmriprep concern; lytemaps doesn't enter.
- **Atlas-aware ROI extraction.** That's `neuromaps.Parcellater`'s job; downstream libraries (`nitrix`?) should own it now that we've explicitly cut nilearn.

---

*End of spec.*

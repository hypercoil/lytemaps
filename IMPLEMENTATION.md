# `lytemaps` v0.1 — Implementation plan

**Status:** draft for review
**Companion:** `SPEC.md` in this directory
**Audience:** library author, contributors

This document translates the spec into an executable plan. Calendar weeks are notional. The phase ordering is normative.

**Near-term scope (per author direction):** ship Phases A-B end-to-end, cut a `lytemaps 0.0.4` PyPI release, then return to hyve Phase 5. Phases C-E remain spec'd but land on their own timeline.

---

## 0. Ground rules

- **Repo:** all work in `/Users/rastko/dev/diffprog/lytemaps/`. The package's PyPI name stays `lytemaps`.
- **Versioning:** Phase 0 patches (already applied locally) + Phases A-B → `0.0.4` PyPI release. Phases C-E (nitransforms-backed resampling + compat shim + cleanup) → `0.1.0`.
- **Python support:** `>=3.10`; CI tests 3.12/3.13/3.14 (matches conveyant/hyve-core).
- **Typing:** all new code is `mypy --strict`-clean. Existing neuromaps-ported code is grandfathered; new modules (`entities`, `types`, `datasets/templateflow`, `datasets/fetch`) hold the line.
- **Tests:** new code is unit-tested with `pytest`. Network-touching tests are marked `@pytest.mark.network`; default `pytest tests/` runs network-free only. Three-tier strategy per SPEC §11.7.
- **Definition of done per phase:** (a) deliverables exist, (b) acceptance criteria pass in CI, (c) docstrings + a how-to entry in `docs/` for new public surface.

---

## 1. Phases at a glance

| Phase | Title                                            | Notional duration | Ships in       |
| ----- | ------------------------------------------------ | ----------------- | -------------- |
| A     | Entity vocabulary + spec types                   | 1 wk              | `0.0.4`        |
| B     | templateflow adapter + unified fetcher           | 1.5 wk            | `0.0.4`        |
| C     | nitransforms-backed resampling                   | 1.5 wk            | `0.1.0`        |
| D     | neuromaps compat shim + back-compat trim         | 1 wk              | `0.1.0`        |
| E     | Cleanup + multi-species docs + release           | 0.5 wk            | `0.1.0`        |

Total to `0.1.0`: ~5.5 weeks.
Total to `0.0.4` (the unblock-hyve cut): ~2.5 weeks.

The author-chosen near-term goal is to ship Phases A-B as `0.0.4` so `hyve-neuro.surf_from_archive` can call `lytemaps.fetch_surface(...)` without ad hoc templateflow-vs-OSF logic at the hyve layer.

---

## 2. Phase A — Entity vocabulary + spec types (1 wk)

**Goal:** Lock in the surface every other phase depends on. Pure-Python, stdlib + dataclasses + typing. No network, no nibabel.

### 2.1 Deliverables

- **`src/lytemaps/entities.py`** (~200 LOC)
  - `CANONICAL_ENTITIES: frozenset[str]` — the canonical vocabulary (per SPEC §2.2).
  - `ALIASES: Mapping[str, str]` — `{'den': 'density', 'res': 'resolution', 'space': 'template'}` (note `space` is contextual — see §2.4 below).
  - `normalise(query: Mapping[str, Any], *, context: Literal['template', 'annotation'] = 'template') -> dict[str, Any]` — translates a free-form query (allowing aliases, dropping `None`s) to canonical keys. Context disambiguates the `space` alias: for `template`-context queries, `space=` is treated as an alias of `template=`; for `annotation`-context queries (where `source` is a discriminator), `space=` stays as-is (neuromaps's annotation namespace uses `space=` to mean "the template the annotation lives in").
  - `validate_query(query, fetch_type)` — raises `ValueError` with a helpful message when required entities are missing or values are malformed (e.g. `hemi` outside `{'L', 'R'}`).
- **`src/lytemaps/types.py`** (~250 LOC)
  - Frozen dataclasses: `TemplateSpec`, `AtlasSpec`, `AnnotationSpec`, `SurfaceSpec`, `TransformSpec`.
  - Each carries: the canonical entity tuple, `path: pathlib.Path`, `source: Literal['templateflow', 'osf']`, optional `citation: tuple[str, ...]`, optional `metadata: Mapping[str, Any]`.
  - One-way conversion: `spec.path` returns the filesystem path; specs are *not* path subclasses (would tempt accidental string-coercion).
  - `Spec.from_template_description(json_dict)` classmethod for parsing templateflow's `template_description.json`.
- **`tests/test_entities.py`** + **`tests/test_types.py`** — unit tests with no network.

### 2.2 API skeleton

```python
# lytemaps/entities.py
from typing import Any, Literal, Mapping

CANONICAL_ENTITIES = frozenset({
    'template', 'atlas', 'cohort', 'density', 'resolution', 'hemi',
    'desc', 'suffix', 'extension', 'label', 'scale', 'segmentation',
    'space', 'source', 'tags', 'from_template', 'to_template', 'mode',
})

ALIASES: Mapping[str, str] = {
    'den': 'density',
    'res': 'resolution',
}

CONTEXT_ALIASES: Mapping[str, Mapping[str, str]] = {
    'template':  {'space': 'template'},
    'atlas':     {'space': 'template'},
    'transform': {},  # 'space' is meaningful here as a separate entity
    'annotation': {}, # 'space' stays as the canonical name
}

HEMI_VALUES = frozenset({'L', 'R'})

def normalise(
    query: Mapping[str, Any],
    *,
    context: Literal['template', 'atlas', 'annotation', 'transform'] = 'template',
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    context_aliases = CONTEXT_ALIASES.get(context, {})
    for raw_key, value in query.items():
        if value is None:
            continue
        canonical = ALIASES.get(raw_key, context_aliases.get(raw_key, raw_key))
        if canonical not in CANONICAL_ENTITIES:
            raise ValueError(
                f'Unknown entity {raw_key!r}; canonical entities: '
                f'{sorted(CANONICAL_ENTITIES)}.'
            )
        out[canonical] = value
    return out

def validate_query(
    query: Mapping[str, Any],
    *,
    fetch_type: Literal['template', 'atlas', 'annotation', 'transform', 'surface'],
) -> None:
    ...
```

### 2.3 Acceptance

- `normalise(template='fsLR', den='32k')` returns `{'template': 'fsLR', 'density': '32k'}`.
- `normalise(template='fsLR', frobnicate=1)` raises `ValueError` mentioning the canonical entity list.
- `normalise(space='fsLR', context='annotation')` returns `{'space': 'fsLR'}` (the alias rewrite is *not* applied in annotation context).
- `validate_query({'template': 'fsLR'}, fetch_type='surface')` raises with "surface fetches require `hemi=` and `suffix=`".
- Round-trip: `TemplateSpec.from_template_description(json.loads(...))` correctly parses templateflow's `template_description.json`.
- All entity-name lookups are O(1).

### 2.4 Notes / risks

- **Context-sensitive aliasing of `space`.** In templateflow, `space=` and `template=` are *both* meaningful and distinct (a file can be in template `MNI152NLin2009cAsym`'s space but live under `tpl-fsLR`'s atlas tree). In neuromaps, `space=` is the annotation's template namespace. We disambiguate by `context=` rather than by trying to be clever. The default (`context='template'`) treats `space=` as `template=` because that's the dominant call shape.
- **The `from_template`/`to_template`/`mode` entities** are only valid in `context='transform'`. The validator enforces this.

---

## 3. Phase B — templateflow adapter + unified fetcher (1.5 wk)

**Goal:** Route every fetch query through templateflow first, OSF second, with a single public API.

### 3.1 Deliverables

- **`src/lytemaps/datasets/templateflow.py`** (~300 LOC)
  - `try_match(query) -> MatchResult` — consults the templateflow skel (offline, no network) to see if the query matches a templateflow-indexed file. Returns `MatchResult(found: bool, paths: tuple[Path, ...] | None)`.
  - `fetch(query, *, verbose=1) -> list[Path]` — actually triggers `templateflow.api.get(...)` with the entities translated to templateflow's keyword surface.
  - `to_templateflow_kwargs(query: dict) -> dict` — the entity-name translation map (`density`→`density`, `resolution`→`resolution`, `template`→`template`, etc.). One reason templateflow is easy to adapt: most canonical names already match.
- **`src/lytemaps/datasets/fetch.py`** (~250 LOC)
  - `fetch(query, *, context, as_spec, data_dir, verbose) -> Path | list[Path] | Spec | list[Spec]` — the unified entry point. Pseudocode in SPEC §7.
  - `_resolve_via_templateflow(query) -> list[Path] | None`
  - `_resolve_via_osf(query) -> list[Path] | None`
  - `_to_spec(path, query, source) -> Spec`
- **New public functions** added at `lytemaps/datasets/__init__.py`:
  - `fetch_template(template, *, suffix, hemi, density, resolution, desc, cohort, label, extension, data_dir, as_spec, verbose)`
  - `fetch_surface(template, *, density, hemi, suffix='midthickness', extension='.surf.gii', cohort, data_dir, as_spec, verbose)`
  - `fetch_transform(from_template, to_template, *, mode='image', suffix='xfm', extension, data_dir, as_spec, verbose)`
  - `fetch_atlas(...)` — keyword-form is the new templateflow-flavour primary call; positional form `fetch_atlas(atlas, density)` emits `DeprecationWarning` and routes to `fetch_template`. (Per SPEC §11.1.)
  - `available_templates(species=None) -> list[str]`
  - `available_atlases(template=None) -> list[str]`
  - `template_description(template) -> dict`
  - `template_citations(template, bibtex=False) -> list[str]`
- **`pyproject.toml`** dependency update: add `templateflow >= 25.1` to runtime deps. Pyproject keeps `requests` (already implicit via OSF) explicit.
- **Trim `osf.json`**: remove templateflow-superseded entries for `fsLR`, `fsaverage`, `MNI152` templates. `civet`, `regfusion`, and the ~200 annotations stay. The original `osf.json` is preserved as `osf-legacy.json` for one release in case a deployment needs it.
- **`tests/test_templateflow_adapter.py`** + **`tests/test_fetch.py`** — `@pytest.mark.network` marker; the default `pytest` invocation skips network tests. Local tier exercises `try_match` against the skel (no downloads).

### 3.2 API skeleton

```python
# lytemaps/datasets/fetch.py
from typing import Any, Literal
from pathlib import Path

from ..entities import normalise, validate_query
from ..types import Spec, TemplateSpec, SurfaceSpec  # etc.
from . import templateflow as tf
from . import osf as osf_backend


def fetch(
    query: dict[str, Any],
    *,
    context: Literal['template', 'atlas', 'annotation', 'transform', 'surface'],
    as_spec: bool = False,
    data_dir: Path | None = None,
    verbose: int = 1,
) -> Path | list[Path] | Spec | list[Spec]:
    q = normalise(query, context=_normalise_context(context))
    validate_query(q, fetch_type=context)

    if context != 'annotation':
        tf_match = tf.try_match(q)
        if tf_match.found:
            paths = tf.fetch(q, verbose=verbose)
            return _shape_return(paths, query=q, source='templateflow', as_spec=as_spec, context=context)

    osf_match = osf_backend.try_match(q, data_dir=data_dir)
    if osf_match.found:
        paths = osf_backend.fetch(q, data_dir=data_dir, verbose=verbose)
        return _shape_return(paths, query=q, source='osf', as_spec=as_spec, context=context)

    raise FileNotFoundError(
        f'No backend matched query {q}. Tried templateflow + OSF.'
    )
```

```python
# lytemaps/datasets/__init__.py additions
def fetch_surface(
    template: str,
    *,
    density: str | None = None,
    hemi: str | None = None,
    suffix: str = 'midthickness',
    extension: str = '.surf.gii',
    cohort: int | None = None,
    data_dir: Path | None = None,
    as_spec: bool = False,
    verbose: int = 1,
) -> Path | SurfaceSpec:
    return fetch(
        {
            'template': template, 'density': density, 'hemi': hemi,
            'suffix': suffix, 'extension': extension, 'cohort': cohort,
        },
        context='surface', as_spec=as_spec, data_dir=data_dir, verbose=verbose,
    )
```

### 3.3 Acceptance

- `lytemaps.datasets.fetch_surface(template='fsLR', density='32k', hemi='L')` returns a `Path` to the templateflow-cached `tpl-fsLR_den-32k_hemi-L_midthickness.surf.gii`. No OSF traffic.
- `lytemaps.datasets.fetch_surface(template='civet', density='41k', hemi='L')` returns a `Path` from lytemaps's OSF cache (CIVET isn't in templateflow).
- `lytemaps.datasets.fetch_surface(template='NMT31Sym', hemi='L', suffix='midthickness')` returns a `Path` from templateflow's macaque corpus (new multi-species capability).
- `lytemaps.datasets.fetch_atlas(atlas='fsLR', density='32k')` (positional) emits a `DeprecationWarning` and returns the surface template `Bunch` (legacy back-compat).
- `lytemaps.datasets.fetch_atlas(template='fsLR', atlas='Schaefer2018', scale=400)` (keyword) returns the Schaefer400 parcellation from templateflow.
- `lytemaps.datasets.fetch_template(template='MNI152NLin2009cAsym', suffix='T1w', resolution=1)` returns a `Path` to the templateflow-cached volume.
- `lytemaps.datasets.fetch_transform(from_template='MNI152NLin6Asym', to_template='MNI152NLin2009cAsym', mode='image')` returns a `Path` to the xfm.
- `lytemaps.datasets.available_templates()` returns ≥30 templates (the templateflow corpus) + `civet` (OSF-only).
- `lytemaps.datasets.available_templates(species='macaque')` returns `['NMT31Sym']`.
- The local-tier tests (no network) pass; the network tier (downloads, gated by marker) runs nightly.
- The Phase 0 `lytemaps.compat.neuromaps.datasets.fetch_annotation` shim isn't yet in place (that's Phase D); but the existing `lytemaps.datasets.fetch_annotation` continues to work via the OSF backend.

### 3.4 Notes / risks

- **`templateflow` import cost.** Importing `templateflow.api` triggers the skel-extraction-if-missing dance. To keep `import lytemaps` fast and offline-safe, lytemaps imports `templateflow.api` lazily — at first call to `fetch_template` / `fetch_surface` / etc.
- **`bids` (pyBIDS) is a heavy transitive dep.** Per SPEC §11.6, accepted. Document in the README.
- **Schemas for `Bunch` returns.** `fetch_fsaverage(density='41k')` currently returns a `Bunch` whose attributes are paths (`pial`, `white`, `midthickness`, …). Phase B preserves this — `fetch_fsaverage` is implemented as a thin wrapper that does several `fetch_surface` calls under the hood and stuffs the results into a Bunch. Phase D adds `Bunch.spec` for a richer view.
- **The 4 historical `fetch_*` functions.** `fetch_fsaverage`, `fetch_fslr`, `fetch_civet`, `fetch_mni152` are preserved verbatim from neuromaps's signature. Their bodies are rewritten to delegate to the new unified path. Tests for back-compat: a user who pinned to `from lytemaps.datasets import fetch_fsaverage` sees no behaviour change.
- **`fetch_annotation` stays on OSF.** templateflow doesn't host the neuromaps annotation corpus (SPEC §7 rule 3); routing annotation queries direct to OSF skips the templateflow check entirely.
- **Cache cohabitation.** Phase B doesn't move any files between caches. templateflow files stay under `$TEMPLATEFLOW_HOME`; OSF files stay under `$NEUROMAPS_DATA`. Existing users with either cache see no re-download.

---

## 4. Phase B-cap — `lytemaps 0.0.4` release (0.5 wk)

**Goal:** publish a PyPI release containing Phase 0 patches + Phases A-B, so `hyve-neuro` can declare `lytemaps >= 0.0.4` and call `fetch_surface` without ad hoc fallback logic.

### 4.1 Deliverables

- **Version bump:** `0.0.4.dev0` → `0.0.4`.
- **CHANGELOG.md** (new file): document the Phase 0 fixes + Phase A/B additions.
- **README.md update:**
  - Document the new `fetch_*` entry points.
  - Document the templateflow-first / OSF-fallback model.
  - Add multi-species coverage examples (NMT31Sym macaque, WHS rat).
  - Update the Roadmap section to mark items now complete.
- **PyPI publish:** `python -m build`, `twine upload`. The user owns the credentials.

### 4.2 Acceptance

- A fresh `pip install lytemaps==0.0.4` in a clean venv works on Python 3.10, 3.12, 3.13, 3.14.
- `python -c "import lytemaps; lytemaps.datasets.fetch_surface(template='fsLR', density='32k', hemi='L')"` returns a `Path` after first call (which downloads via templateflow's S3) and a cached `Path` on subsequent calls.

### 4.3 Hand-off

After this cap, the author returns to **hyve Phase 5** (`hyve-neuro` surface primitives). `hyve_neuro.surf_from_archive(template, hemi, projection)` is a thin wrapper around `lytemaps.fetch_surface(...)`.

---

## 5. Phase C — nitransforms-backed resampling (1.5 wk)

**Goal:** Drop nilearn from `transforms.py`; drop Workbench from the common surface-resampling paths; centralise resampling kernels.

### 5.1 Status (2026-05-13)

The vol2surf and surf2surf kernels shipped earlier than originally planned, driven by the hyve Figure 4 reproduction needing them. Concretely on disk:

- `src/lytemaps/resampling/` is now a package, not a flat module. Legacy orchestrator (`resample_images`, `downsample_only`, `transform_to_*`, `mni_transform`) lives in `_orchestrate.py`; re-exported through `__init__.py` so existing imports (`from lytemaps.resampling import resample_images`) still work.
- `volume_to_surface.py` — `sample_volume_onto_surface(volume, vertices, faces, *, method, volume_frame, surface_frame, fill_value, mask, threshold, check_frames)`. Header-based volume-frame auto-detect via sform/qform xform codes; `{'RAS','MNI'}` alias rule; per-timepoint loop for 4-D; `_sanity_check_frames` warn for far-out-of-bbox vertices.
- `surface_to_surface.py` — `resample_surface_metric(metric, src_sphere, trg_sphere, ...)` kernel + `resample_metric_between(metric, src_template, src_density, trg_template, trg_density, hemi, ...)` convenience that fetches the right spheres (bare for same-template, registered with asymmetric-direction fallback for cross-template).
- `_nitransforms.py` — internal adapter with lazy nitransforms imports. `_to_surface_mesh` coercion accepts (verts, faces) tuples / GiftiImage / SurfaceMesh.
- `nitransforms >=25.1` is now a runtime dep.
- `fetch_surface` gained a `space=` kwarg; surface-context entity normalisation no longer rewrites `space→template` (it now correctly filters the BIDS `space-X` filename entity, distinguishing bare vs registered spheres).
- pre-existing scipy compat: `scipy.special.btdtr` → `betainc`; `_chk2_asarray` no longer raises on empty inputs.

Test coverage: 26 new tests across `test_resampling_nt_adapter.py`, `test_volume_to_surface.py`, `test_surface_to_surface.py`; full sweep is 144 passed / 78 xfailed / 0 failed.

### 5.2 Outstanding

The original §5 deliverables that did **not** ship in this round:

- **Re-body `transforms.civet_to_fslr` / `fslr_to_fsaverage` / etc. to delegate** to `resample_surface_metric`. The legacy implementations call `wb_command` directly; the rebody would drop Workbench as a runtime dep for the barycentric path. Acceptance target: 78 → ~half xfail count.
- **`resample_surface_label`** (nearest-neighbour for label volumes) — nitransforms 25.x doesn't ship label-resample on surfaces; this stays on `wb_command` for now. Document the gap.
- **`src/lytemaps/workbench.py`** with `WorkbenchRequired` error class and optional-dep detection for the modes that still need it.
- **`resample_volume`** (volume → volume). Out of scope for the Figure 4 unblock; tracked for future need.

These are not blocking any current downstream consumer. The legacy `mni152_to_*` regfusion path still works (and hyve-neuro's `surf_scalars_from_nifti` dispatches to it for MNI152 → fsaverage/fsLR/civet); the legacy `transforms.civet_to_fslr` etc. still work via `wb_command` for users who have it. Defer until a hyve / downstream user actually files a bug.

---

## 6. Phase D — neuromaps compat shim + back-compat trim (1 wk)

**Goal:** drop-in replacement for neuromaps's spatial-reference imports; clean removal of nilearn/sklearn-dependent surfaces.

### 6.1 Deliverables

- `src/lytemaps/compat/neuromaps/` — re-exports under exact neuromaps path layout. A user replaces `from neuromaps.datasets import fetch_annotation` with `from lytemaps.compat.neuromaps.datasets import fetch_annotation` and ships.
- `Bunch.spec` property — returns a `TemplateSpec`/etc. for the legacy `Bunch`-returning fetchers.
- `stats.compare_images` switches RNG seeding from `sklearn.utils.check_random_state` to `numpy.random.default_rng`. Documented as a breaking change for callers passing `np.random.RandomState` objects.
- Remove `lytemaps.nulls` (unused), `lytemaps.datasets.upload_annotation` (Heroku-dead), `Bunch.deprecated_keys` (unused).

### 6.2 Acceptance

- A user with a neuromaps script does `pip install lytemaps; sed -i 's/^from neuromaps/from lytemaps.compat.neuromaps/' *.py` and their code runs unchanged.

---

## 7. Phase E — Cleanup + multi-species docs + release (0.5 wk)

**Goal:** ship `0.1.0`.

### 7.1 Deliverables

- Final pruning pass. README updated with the full v0.1 feature surface.
- Documentation: how-to guides for each new entry point. Multi-species examples (rat/mouse/macaque/marmoset).
- `0.1.0` PyPI release.

### 7.2 Acceptance

- A fresh `pip install lytemaps==0.1.0` works on Python 3.10-3.14.
- Documented multi-species example renders an NMT31Sym macaque surface mesh through nitransforms-resampling.

---

## 8. Cross-cutting concerns

### 8.1 Test stratification (per SPEC §11.7)

```
tests/
├── unit/             # @pytest.mark default (no network); runs on every PR
├── network/          # @pytest.mark.network — downloads real bytes; nightly
└── slow/             # @pytest.mark.slow — full resampling tests; nightly
```

`pytest.ini` defaults to `-m "not network and not slow"`.

### 8.2 Caching

Existing `$NEUROMAPS_DATA` and `$TEMPLATEFLOW_HOME` caches are reused. No new env var. Tests use `tmp_path` fixture for cache isolation.

### 8.3 Type-checking

`mypy --strict src/lytemaps/entities.py src/lytemaps/types.py src/lytemaps/datasets/{fetch,templateflow}.py` passes from Phase A onwards. Legacy modules (`images.py`, `transforms.py`, `caret.py`, etc.) are grandfathered as `mypy --strict-optional` only; full strict-mode is a Phase E task.

### 8.4 Lint

`ruff check src/lytemaps`. Matches conveyant's lint policy (79-char line length, the standard E/F/W/I001 ruleset).

### 8.5 Documentation tooling

Existing structure (top-level README only) is preserved through Phase B. Phase E adds Quarto docs mirroring conveyant's structure (`docs/explanation`, `docs/how-to`, `docs/reference`, `docs/tutorials`).

---

## 9. Risks and unknowns

### 9.1 Phase A risks

- **Context-sensitive aliasing edge cases.** `space=` means different things in different contexts. The disambiguation rule is documented and tested, but a user mixing template + annotation queries in one call (does anybody?) could hit confusion. **Mitigation:** the unified `fetch()` requires an explicit `context=`; the user-facing wrappers (`fetch_surface`, `fetch_annotation`) hard-code it.

### 9.2 Phase B risks

- **templateflow skel stale.** The shipped skel zip is regenerated on each templateflow client release. A lytemaps deployment that pins `templateflow==25.1.1` might miss a template added in `25.2.0`. **Mitigation:** `templateflow >= 25.1.1` minimum; document `templateflow.api.update()` for users who want a fresh skel.
- **OSF backend silent failures.** The existing `_match_annot()` returns no error for queries that match nothing. **Mitigation:** the new `fetch()` raises `FileNotFoundError` with a diagnostic listing what entities were normalised to, what backends were tried, and what each backend's match-count was.
- **`fetch_atlas` deprecation churn.** Existing neuromaps users who call `fetch_atlas(atlas='fsLR', density='32k')` keyword-style will now hit the templateflow-flavour path (which expects `atlas=` to mean a parcellation). **Mitigation:** in Phase B, `fetch_atlas` heuristically detects "is `atlas` one of the historical 4 templates?" and routes appropriately, with a `DeprecationWarning` in both shapes recommending the new explicit `fetch_template` / `fetch_atlas` distinction.
- **pyBIDS dependency size.** Pulling pandas + formulaic is non-trivial. **Mitigation:** accepted in SPEC §11.6.

### 9.3 Out-of-band concerns

- **PyPI conveyant version skew.** The local conveyant has diverged from PyPI's `0.0.3`. lytemaps doesn't depend on conveyant, so this doesn't matter — flagged only because both libraries are in this monorepo.

---

## 10. Immediate next actions

To start tomorrow:

1. **Bootstrap a fresh lytemaps venv:** `cd lytemaps && rm -rf .venv && python -m venv .venv && source .venv/bin/activate && pip install -e .[dev] templateflow griffe`.
2. **Phase A starts:** write `src/lytemaps/entities.py` and `src/lytemaps/types.py` with their full test suites. Pure Python, no network, no nibabel. ~3-4 days at moderate pace.
3. **Phase A acceptance review** before starting Phase B (one-day-buffer for spec adjustments based on what implementation surfaces).

That's the on-ramp. Phases B onward proceed as specified.

---

*End of plan.*

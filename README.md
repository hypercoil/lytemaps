# `lytemaps`

A neuromaps-compatible spatial-reference library for Python, backed by the [nipreps](https://nipreps.org) ecosystem.

`lytemaps` started life as a minimal fork of [`neuromaps`](https://github.com/netneurolab/neuromaps)'s spatial-reference layer with `pooch` substituted for `nilearn`'s download functionality. As of v0.0.4 it has expanded into a unified fetcher that prefers [`templateflow`](https://www.templateflow.org/) when that backend indexes a requested resource, falls back on the original neuromaps OSF corpus otherwise, and exposes a non-strict superset of the neuromaps API. The intermediate-term roadmap (see `SPEC.md`) replaces ad hoc resampling with [`nitransforms`](https://github.com/nipy/nitransforms) and makes Connectome Workbench an optional rather than required dependency.

## Quick start

```python
import lytemaps
from lytemaps.datasets import fetch_surface, fetch_template, fetch_atlas

# Fetch a templateflow-hosted cortical surface mesh.
mesh_path = fetch_surface(template='fsLR', density='32k', hemi='L')
# /Users/.../templateflow/tpl-fsLR/tpl-fsLR_den-32k_hemi-L_midthickness.surf.gii

# Or with the typed-spec return shape:
spec = fetch_surface(template='fsLR', density='32k', hemi='L', as_spec=True)
spec.template, spec.density, spec.hemi  # ('fsLR', '32k', 'L')
spec.path                                 # PosixPath(...)
spec.source                               # 'templateflow'

# Macaque cortical surfaces — new multi-species capability:
fetch_surface(template='NMT31Sym', hemi='L', suffix='midthickness')

# A parcellation attached to a template:
fetch_atlas(template='fsLR', atlas='Schaefer2018', scale=400)

# A volumetric template:
fetch_template(template='MNI152NLin2009cAsym', suffix='T1w', resolution=1)

# A transform between template spaces:
from lytemaps.datasets import fetch_transform
fetch_transform(from_template='MNI152NLin6Asym',
                to_template='MNI152NLin2009cAsym', mode='image')
```

The legacy neuromaps-compatible fetchers (`fetch_fsaverage`, `fetch_fslr`, `fetch_civet`, `fetch_mni152`, `fetch_annotation`, `available_annotations`, `available_tags`) all continue to work unchanged.

## What's new in 0.0.4

- **Templateflow integration** as a first-class query target. Resources templateflow indexes (human + non-human surface templates, ~25 atlases, volumetric warps) are reached through `templateflow.api`; OSF stays the fallback for neuromaps-only content (CIVET, the ~200 annotation corpus, registration-fusion warps).
- **Multi-species coverage** through templateflow: macaque (NMT31Sym, including cortical surfaces!), marmoset (VALiDATe29), rat (WHS, Fischer344), mouse (MouseIn).
- **Canonical entity vocabulary** with neuromaps-compatible aliases (`den` → `density`, `res` → `resolution`, `space` → `template`). See `lytemaps.entities`.
- **Typed spec dataclasses** (`TemplateSpec`, `SurfaceSpec`, `AtlasSpec`, `AnnotationSpec`, `TransformSpec`). All carry the canonical entity tuple, source-backend provenance, optional citation hints. All are `os.PathLike` (so `open(spec)` works). See `lytemaps.types`.
- **Python 3.14 compatibility**: dropped `pkg_resources` (replaced with `importlib.resources`); vendored `scipy.stats._chk2_asarray` so the stats helper survives scipy private-API churn.

See `CHANGELOG.md` for the full release notes.

## What's coming in 0.1.0

The `SPEC.md` and `IMPLEMENTATION.md` documents in this repo lay out the full v0.1 plan. Highlights still to land:

- **`nitransforms`-backed resampling** — volume and plain barycentric surface resampling move off nilearn / Connectome Workbench. Workbench remains an optional dependency for ADAP_BARY_AREA / label-resample / ROI-aware modes until nitransforms grows them upstream.
- **`lytemaps.compat.neuromaps`** drop-in shim — replace `from neuromaps.X import Y` with `from lytemaps.compat.neuromaps.X import Y` and code runs unchanged.
- **Cleanup pass** — remove the unused `nulls/` directory, the Heroku-backed `upload_annotation` workflow, and the `Bunch.deprecated_keys` mechanism.

## Citing

If you use `lytemaps`, please follow the citation prescriptions from [neuromaps](https://github.com/netneurolab/neuromaps), [templateflow](https://www.templateflow.org/), and [pooch](https://github.com/fatiando/pooch). Specifically: note that you used `lytemaps`, that it comprises code derived from `neuromaps` with `pooch`-based and `templateflow`-API-backed fetchers, and cite the `neuromaps`, `templateflow`, and `pooch` papers.

## License

Most code derives from the `neuromaps` repository (Creative Commons Attribution-NonCommercial-ShareAlike 4.0). The exception is a few utility functions in `src/lytemaps/utils.py` and `src/lytemaps/datasets/utils.py`, taken from `nilearn` and `sklearn` (3-clause BSD). As code is rewritten into our own implementations, the relicensing will follow. See `LICENSE`.

## Roadmap

- [x] Implement `pooch`-based data fetchers for `neuromaps` datasets (0.0.3)
- [x] Python 3.14 compatibility (drop `pkg_resources`, vendor `_chk2_asarray`) (0.0.4)
- [x] Templateflow as a first-class query target (0.0.4 — this release)
- [x] Multi-species coverage (macaque NMT31Sym surfaces, rat/mouse/marmoset volumes) (0.0.4)
- [x] Typed spec dataclasses with entity metadata (0.0.4)
- [ ] `nitransforms`-backed resampling; Workbench-becomes-optional (planned for 0.1.0)
- [ ] `lytemaps.compat.neuromaps` drop-in shim (planned for 0.1.0)
- [ ] Token-based authentication for restricted OSF datasets (planned for 0.1.0)
- [ ] Cleanup: remove `nulls/`, Heroku upload workflow, `Bunch.deprecated_keys` (planned for 0.1.0)
- [ ] Python Array API portability for GPU-backed resampling (planned for 0.2.0+)

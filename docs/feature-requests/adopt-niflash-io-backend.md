# Feature request: adopt niflash as lytemaps's neuroimaging I/O backend — retire direct nibabel

**From**: `niflash` (the ecosystem's new engine-free legacy-neuroimaging I/O
library — a verbatim extraction of `thrux/io`; the sole nibabel importer; carries
no jax / nitrix / thrux dependency; returns bare numpy arrays + JAX-free metadata
records)
**To**: `lytemaps` (`src/lytemaps/images.py`, `transforms.py`,
`resampling/*` — the atlas/surface/template load-transform-save path)
**Date**: 2026-08-20
**Status**: **PROPOSED (evidence-first)** — pinned to niflash `8e6d931` and
lytemaps `main@d67ed04`. lytemaps is a fork of `netneurolab/neuromaps`; it has no
`docs/feature-requests/` today, so this dir + index are established here to hold
the proposal in-repo (mirroring the ecosystem convention). Filing an upstream
GitHub issue on `hypercoil/lytemaps` is the maintainers' call and is **not** done
by this doc.

> **Context.** lytemaps is a leaf consumer of legacy neuroimaging I/O: it fetches
> brain atlases / annotation maps / templates (GIfTI surfaces, NIfTI volumes,
> CIfTI dlabel) and resamples between them. It touches `nibabel` directly at nine
> `src/` sites and declares `nibabel >= 3.0.0` in `pyproject.toml:29`. Everything
> lytemaps needs at that boundary is bare arrays + geometry (vertices, triangles,
> pointsets, affines) — never a JAX container — which is exactly what niflash
> returns, without pulling an engine into an atlas library.

## The gap

`nibabel` is imported and used directly across the I/O + transform surface:

- `src/lytemaps/images.py:11–13` — `import nibabel as nib`;
  `from nibabel.filebasedimages import ImageFileError`
- `images.py:113,137,167` — `nib.load(fn)` (GIfTI / NIfTI loads)
- `images.py:220,572` — `.get_fdata()` (volume extract)
- `images.py:212,348,352,376,404,408` — `.agg_data()` (surface extract)
- `images.py:116,259,286,318` — `nib.save(img, fn)` (write)
- `images.py:39–44,89–94` — `nib.gifti.GiftiDataArray` / `nib.GiftiImage`
  (construct GIfTI containers **de novo**)
- `transforms.py:11`, `resampling/_orchestrate.py:7`,
  `resampling/_nitransforms.py:6` — `import nibabel as nib`
- `pyproject.toml:29` — `nibabel >= 3.0.0` dependency

## The ask

**(a) Route the load / extract / save seams through niflash (drop-in).**

| lytemaps today | niflash |
|---|---|
| `nib.load(gii)` + `.agg_data()` | `niflash.read_gifti(path)` → `SurfaceImage` (pointsets / triangles / data arrays as numpy) |
| `nib.load(nii)` + `.get_fdata()` + `.affine` | `niflash.read_nifti(path)` → `VolumeImage` (`materialise()` + `affine`) |
| `nib.load(dlabel)` | `niflash.read_cifti(path)` → `GreyImage` |
| `nib.save(img, fn)` | `niflash.write_gifti` / `write_nifti` (byte-identical to nibabel) |

**(b) Contain the de-novo GIfTI construction sites** (`images.py:39–44,89–94`,
which build `GiftiDataArray` / `GiftiImage` from scratch for round-tripping and
resampling output). These are the one non-drop-in surface. Two options: (i) build
via `niflash.nibabel_adapter` (`from_nibabel` / `to_nibabel`) during a transition,
or (ii) refactor them onto niflash's `SurfaceImage` record + `write_gifti`. This
is the containable residual — a handful of sites, all in `images.py`.

**(c) Drop `nibabel` from `pyproject.toml` once (a)+(b) land.** niflash becomes
lytemaps's sole legacy-I/O dependency; nibabel moves behind niflash's boundary.

## Evidence

- **`G-DROP-IN` byte-identity** (niflash `8e6d931`): niflash's bytes are
  byte-for-byte `thrux.io`'s / nibabel's across nifti1/nifti2/gifti/cifti2, so
  atlases and surfaces lytemaps loads are unchanged.
- **Write is byte-identical to nibabel**
  (`niflash …/test_perf_gates.py::test_write_is_byte_identical_to_nibabel`) — a
  saved `.gii` / `.nii.gz` is byte-for-byte what nibabel would have written, so
  no downstream neuromaps/HCP tool sees drift.
- niflash carries **no jax / thrux / nitrix**, so adoption does not pull the
  numerics engine into an atlas library.

## Migration & rollback

- Reversible per seam; the load/extract path (a) is a literal call swap, the
  construct path (b) is isolated to `images.py`. Keep nibabel one release behind
  a flag if desired.
- Orthogonal to the v0.1.0 resampling refactor (SPEC §5.2–§5.3) — can land after.
- Version pin: depend on niflash's GA tag (currently unreleased — `8e6d931`);
  goldens shared via `niflash.testing`.

## Related

- Upstream sibling: thrux
  [`adopt-niflash-as-io-boundary`](../../../thrux/docs/feature-requests/adopt-niflash-as-io-boundary.md).

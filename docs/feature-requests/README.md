# lytemaps feature requests — index

Cross-repo and in-repo feature requests live here, **one doc per proposal**.
**Check this index before filing a new one** — it is the duplicate-issue guard:
if a gap already has a doc, add to that doc rather than opening a parallel one.
(Convention paralleled from `thrux/docs/feature-requests` and the other diffprog
repos.)

Each doc opens with a metadata block — **From / To / Date / Status** — then
states the gap, the ask, and the evidence. `From` / `To` name the direction of
the request across repos (or in-repo). lytemaps is a fork of
`netneurolab/neuromaps`; where a request also warrants an upstream conversation,
that is filed as a GitHub issue on `hypercoil/lytemaps` separately and
cross-referenced from the doc.

## Active

| Doc | From | What it is | Status |
|---|---|---|---|
| [`adopt-niflash-io-backend.md`](adopt-niflash-io-backend.md) | `niflash` | Retire lytemaps's direct `nibabel` (nine `src/` sites in `images.py` / `transforms.py` / `resampling/`; `nibabel >= 3.0.0` in `pyproject.toml`) in favour of `niflash` — the engine-free legacy-I/O library (bare numpy arrays + JAX-free records, no jax/thrux/nitrix). Load/extract/save seams are a drop-in (`read_gifti`/`read_nifti`/`read_cifti`, byte-identical `write_*`); the de-novo GIfTI-construction sites are the one containable residual (via `nibabel_adapter` or a `SurfaceImage` refactor) | **PROPOSED (evidence-first)** (2026-08-20) — green `G-DROP-IN` byte-identity + write byte-identical-to-nibabel; pinned niflash `8e6d931` |

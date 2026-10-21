"""Thin nitransforms adapter for vol2surf and surf2surf kernels.

Internal -- public callers go through
:mod:`lytemaps.resampling.volume_to_surface` and
:mod:`lytemaps.resampling.surface_to_surface`. The split exists
so the nitransforms import stays *lazy* (deferred to first call)
and isolated to one module, mirroring the templateflow lazy-
import pattern in :mod:`lytemaps.datasets.templateflow`.

Verified against nitransforms 25.1.0:

- ``nt.apply(Affine(np.eye(4)), volume, reference=mesh, order=k)``
  samples ``volume`` at ``mesh``'s vertex positions. ``order=0``
  -> nearest neighbour, ``order=1`` -> trilinear. Returns a plain
  ``np.ndarray`` of shape ``(npoints,)`` for 3-D volumes or
  ``(..., npoints)`` for higher-D inputs.
- ``ns.SurfaceResampler(reference=ref_mesh, moving=mov_mesh)``
  + ``.apply(x, normalize='element')`` resamples a per-vertex
  metric across two spherical correspondences. ``x`` of shape
  ``(..., npoints_mov)`` returns ``(..., npoints_ref)``.

Both ``reference`` and ``moving`` are :class:`nitransforms.surface.SurfaceMesh`
instances. The :func:`_to_surface_mesh` coercion below accepts
the array-pair and GiftiImage forms our public APIs take.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Literal, Tuple, Union

import nibabel as nib
import numpy as np

if TYPE_CHECKING:  # pragma: no cover -- type-checking only
    from nitransforms.surface import SurfaceMesh

# Type aliases for the inputs the kernels accept.
VerticesAndFaces = Tuple[np.ndarray, np.ndarray]
SurfaceLike = Union[VerticesAndFaces, nib.gifti.gifti.GiftiImage, "SurfaceMesh"]


def _to_surface_mesh(surface: SurfaceLike) -> "SurfaceMesh":
    """Coerce a surface input into a nitransforms ``SurfaceMesh``.

    Accepts a ``(vertices, faces)`` tuple, a
    :class:`nibabel.GiftiImage`, or a pass-through
    ``SurfaceMesh``.
    """
    from nitransforms.surface import SurfaceMesh

    if isinstance(surface, SurfaceMesh):
        return surface
    if isinstance(surface, nib.gifti.gifti.GiftiImage):
        return SurfaceMesh(surface)
    if isinstance(surface, tuple) and len(surface) == 2:
        vertices, faces = surface
        return SurfaceMesh.from_arrays(
            np.asarray(vertices), np.asarray(faces),
        )
    raise TypeError(
        f"Expected (vertices, faces) tuple, GiftiImage, or "
        f"SurfaceMesh; got {type(surface).__name__}."
    )


def _vol2surf_via_nt(
    volume: nib.Nifti1Image,
    vertices: np.ndarray,
    faces: np.ndarray,
    *,
    method: Literal["nearest", "linear"] = "linear",
    fill_value: float = 0.0,
) -> np.ndarray:
    """Sample ``volume`` at ``vertices`` via nitransforms.

    Identity-affine resample: the mesh's vertex positions are
    interpreted as RAS+ coordinates in the volume's frame.
    Frame translation, if needed, is the caller's responsibility
    -- apply the inverse mapping to ``vertices`` before calling.
    ``fill_value`` is plumbed through nitransforms's ``cval`` --
    vertices outside the volume's bounding box receive that
    value (with the default ``mode='constant'`` boundary
    handling).
    """
    from nitransforms import apply
    from nitransforms.linear import Affine

    order = 0 if method == "nearest" else 1
    mesh = _to_surface_mesh((vertices, faces))
    xfm = Affine(matrix=np.eye(4))
    out = apply(
        xfm, volume, reference=mesh, order=order, cval=float(fill_value),
    )
    return np.asarray(out)


def _surf2surf_via_nt(
    metric: np.ndarray,
    src_surface: SurfaceLike,
    trg_surface: SurfaceLike,
    *,
    normalize: Literal["element", "sum", "none"] = "element",
) -> np.ndarray:
    """Resample ``metric`` from ``src_surface`` onto ``trg_surface``.

    Both surfaces must be **spherical** (vertices on a sphere
    that registers the two coordinate systems). nitransforms's
    ``SurfaceResampler`` only implements barycentric interpolation;
    method=`'barycentric'` is implicit.

    ``metric`` of shape ``(..., n_src)`` -> ``(..., n_trg)``.
    """
    from nitransforms.surface import SurfaceResampler

    src_mesh = _to_surface_mesh(src_surface)
    trg_mesh = _to_surface_mesh(trg_surface)
    resampler = SurfaceResampler(reference=trg_mesh, moving=src_mesh)
    out = resampler.apply(np.asarray(metric), normalize=normalize)
    return np.asarray(out)


__all__ = [
    "SurfaceLike",
    "VerticesAndFaces",
    "_surf2surf_via_nt",
    "_to_surface_mesh",
    "_vol2surf_via_nt",
]

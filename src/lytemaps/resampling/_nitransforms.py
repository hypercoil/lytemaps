"""Adapter between the resampling kernels and nitransforms.

The public entry points are in :mod:`lytemaps.resampling.volume_to_surface`
and :mod:`lytemaps.resampling.surface_to_surface`. nitransforms is imported
on first call, as templateflow is in :mod:`lytemaps.datasets.templateflow`.

With nitransforms 25.1.0:

- ``nt.apply(Affine(np.eye(4)), volume, reference=mesh, order=k)``
  samples ``volume`` at the vertex positions of ``mesh``: ``order=0`` is
  nearest neighbour, ``order=1`` trilinear. The result is an
  ``np.ndarray`` of shape ``(npoints,)`` for a 3-D volume, and
  ``(..., npoints)`` otherwise.
- ``SurfaceResampler(reference=ref_mesh, moving=mov_mesh).apply(x,
  normalize='element')`` resamples a per-vertex metric between two
  registered spheres: ``x`` of shape ``(..., npoints_mov)`` gives
  ``(..., npoints_ref)``.

:func:`_to_surface_mesh` converts the surface inputs of the public
functions (``(vertices, faces)`` pairs and ``GiftiImage`` objects) to
``nitransforms.surface.SurfaceMesh``.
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
    """Convert `surface` to a nitransforms ``SurfaceMesh``.

    `surface` is a ``(vertices, faces)`` pair, a ``GiftiImage``, or a
    ``SurfaceMesh``, which is returned as is.

    Raises
    ------
    TypeError
        If `surface` is none of these.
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
    """Sample `volume` at `vertices` with nitransforms.

    The vertex positions are taken as RAS+ coordinates in the frame of
    `volume`, with an identity transform; the caller transforms `vertices`
    first if needed. Vertices outside the bounding box of the volume take
    `fill_value` (the ``cval`` of nitransforms, with constant boundary
    mode).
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
    """Resample `metric` from `src_surface` to `trg_surface` with nitransforms.

    Both surfaces must be registered spheres. ``SurfaceResampler``
    interpolates barycentrically, its only method; `metric` of shape
    ``(..., n_src)`` gives ``(..., n_trg)``.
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

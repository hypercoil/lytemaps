"""Volume-to-surface and surface-to-surface resampling.

Kernels backed by nitransforms:

- :func:`sample_volume_onto_surface` samples a NIfTI image at the vertex
  positions of a cortical mesh.
- :func:`resample_surface_metric` and :func:`resample_metric_between`
  interpolate a per-vertex metric barycentrically across spherical
  correspondences.

The kernels take paths, ``GiftiImage`` and ``Nifti1Image`` objects, arrays
and ``(vertices, faces)`` pairs, and depend on no other federation package.

Resampling of a pair of maps to a common space for comparison:

- :func:`resample_images` resamples two maps to a shared space by the
  chosen strategy.
- :func:`downsample_only`, :func:`transform_to_src`,
  :func:`transform_to_trg` and :func:`transform_to_alt` implement those
  strategies.
- :func:`mni_transform` projects an MNI152 volume to a surface space.
"""
from __future__ import annotations

# ``_check_altspec`` is re-exported for callers that import it from
# ``lytemaps.resampling``.
from ._orchestrate import (  # noqa: F401
    _check_altspec,
    downsample_only,
    mni_transform,
    resample_images,
    transform_to_alt,
    transform_to_src,
    transform_to_trg,
)

from .surface_to_surface import (  # noqa: F401
    resample_metric_between,
    resample_surface_metric,
)
from .volume_to_surface import sample_volume_onto_surface  # noqa: F401

__all__ = [
    "downsample_only",
    "mni_transform",
    "resample_images",
    "resample_metric_between",
    "resample_surface_metric",
    "sample_volume_onto_surface",
    "transform_to_alt",
    "transform_to_src",
    "transform_to_trg",
]

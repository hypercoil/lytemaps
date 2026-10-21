"""Resampling -- volume-to-surface, surface-to-surface, and orchestration.

The legacy orchestrator (``resample_images``, ``downsample_only``,
``transform_to_src``, ...) is preserved in :mod:`_orchestrate` and
re-exported here so existing user code that imports from
``lytemaps.resampling`` continues to work.

The Phase C addition is a nitransforms-backed kernel for direct
vol2surf and surf2surf operations. Public entry points:

- :func:`sample_volume_onto_surface` -- sample a NIfTI at the
  positions of a cortical mesh.
- :func:`resample_surface_metric` -- barycentric interpolation of
  a per-vertex metric across spherical correspondences.

The kernels take primitive types (paths, GiftiImage, ndarray,
``(vertices, faces)`` pairs) -- no upstream hyve / hyve-core
typing -- so lytemaps stays a leaf in the package graph.
"""
from __future__ import annotations

# Re-export the legacy orchestrator surface (private helpers
# included so callers / tests that reached into ``resampling``
# as a flat module continue to work after the file→package
# rename).
from ._orchestrate import (  # noqa: F401
    _check_altspec,
    downsample_only,
    mni_transform,
    resample_images,
    transform_to_alt,
    transform_to_src,
    transform_to_trg,
)

# Phase C kernels.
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

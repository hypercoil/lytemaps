"""Resampling of per-vertex metrics between registered spherical surfaces.

:func:`resample_surface_metric` interpolates a metric barycentrically from
one sphere to another with ``nitransforms.surface.SurfaceResampler``. The
two spheres must be registered: spherical surfaces in the same coordinate
convention. :func:`resample_metric_between` fetches such spheres from
templateflow:

- within a template (fsLR 32k to fsLR 164k), the template's spheres at
  the two densities;
- across templates (fsaverage to fsLR), a template-native sphere and a
  sphere of the other template registered to it
  (``tpl-fsaverage_space-fsLR_..._sphere.surf.gii``).

Surfaces are given as ``(vertices, faces)`` tuples, ``nib.GiftiImage``
objects or paths, and the module depends on no other federation package.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Literal, Optional, Union

import nibabel as nib
import numpy as np

from ._nitransforms import SurfaceLike, _surf2surf_via_nt


SphereInput = Union[
    SurfaceLike,
    str,
    os.PathLike,
]


def _coerce_sphere(sphere: SphereInput) -> SurfaceLike:
    """Load a sphere given as a path; return any other input unchanged."""
    if isinstance(sphere, (str, Path, os.PathLike)):
        return nib.load(str(sphere))
    return sphere


def resample_surface_metric(
    metric: np.ndarray,
    src_sphere: SphereInput,
    trg_sphere: SphereInput,
    *,
    method: Literal["barycentric"] = "barycentric",
    normalize: Literal["element", "sum", "none"] = "element",
) -> np.ndarray:
    """Resample `metric` from `src_sphere` to `trg_sphere`.

    Parameters
    ----------
    metric
        Per-vertex metric, ``(..., n_src)``: the last axis is the vertex axis,
        and leading axes are kept, so that ``(T, n_src)`` resamples to
        ``(T, n_trg)``. An ``(n_src, 4)`` array of RGBA values must be
        transposed first.
    src_sphere, trg_sphere
        Registered spheres: ``(vertices, faces)``, ``nib.GiftiImage`` or path.
    method
        Interpolation; ``'barycentric'``, the only method nitransforms
        implements for surfaces.
    normalize
        Normalisation of the nitransforms resampling matrix: ``'element'``
        keeps per-vertex magnitudes, for scalar maps, statistics and RGBA
        values; ``'sum'`` preserves the total, for count maps; ``'none'``
        applies no normalisation.

    Returns
    -------
    np.ndarray
        Resampled metric, ``(..., n_trg)``.

    Raises
    ------
    ValueError
        If `method` is not ``'barycentric'``.
    """
    if method != "barycentric":
        raise ValueError(
            f"method must be 'barycentric'; got {method!r}. "
            f"nitransforms 25.x ships only barycentric "
            f"interpolation for surface resampling."
        )
    src = _coerce_sphere(src_sphere)
    trg = _coerce_sphere(trg_sphere)
    return _surf2surf_via_nt(
        np.asarray(metric), src, trg, normalize=normalize,
    )


def resample_metric_between(
    metric: np.ndarray,
    src_template: str,
    src_density: str,
    trg_template: str,
    trg_density: str,
    hemi: str,
    *,
    method: Literal["barycentric"] = "barycentric",
    normalize: Literal["element", "sum", "none"] = "element",
    data_dir: Optional[Union[str, os.PathLike]] = None,
    verbose: int = 0,
) -> np.ndarray:
    """Resample `metric` between two template surfaces from templateflow.

    The spheres are fetched with :func:`lytemaps.datasets.fetch_surface`:

    - within a template, the template's spheres at the two densities;
    - across templates, the source sphere registered to the target template
      with the target's own sphere, or, where templateflow ships only the
      reverse, the source's own sphere with the target sphere registered to
      the source template.

    Parameters
    ----------
    metric
        Per-vertex metric, ``(..., n_src)``.
    src_template
        Source template (``'fsLR'``, ``'fsaverage'``, ...).
    src_density
        Source density (``'32k'``, ``'164k'``, ...), one published for
        `src_template`.
    trg_template
        Target template.
    trg_density
        Target density, one published for `trg_template`.
    hemi
        ``'L'`` or ``'R'``.
    method
        Interpolation; ``'barycentric'``, the only method nitransforms
        implements for surfaces.
    normalize
        As in :func:`resample_surface_metric`.
    data_dir
        Cache directory. Currently unused by templateflow, which caches in
        ``$TEMPLATEFLOW_HOME``.
    verbose
        Verbosity of the fetch.

    Returns
    -------
    np.ndarray
        Resampled metric, ``(..., n_trg)``.

    Raises
    ------
    FileNotFoundError
        If templateflow ships no sphere pair for the two templates.
    ValueError
        If `method` is not ``'barycentric'``.

    Examples
    --------
    fsLR-32k -> fsLR-164k (cross-density):

    >>> metric = ...  # shape (32492,)
    >>> upsampled = resample_metric_between(
    ...     metric,
    ...     src_template='fsLR', src_density='32k',
    ...     trg_template='fsLR', trg_density='164k',
    ...     hemi='L',
    ... )

    fsaverage-41k -> fsLR-32k (cross-template):

    >>> metric = ...  # shape (40962,)
    >>> downsampled = resample_metric_between(
    ...     metric,
    ...     src_template='fsaverage', src_density='41k',
    ...     trg_template='fsLR', trg_density='32k',
    ...     hemi='L',
    ... )
    """
    data_dir_path = Path(data_dir) if data_dir is not None else None
    src_sphere_path, trg_sphere_path = _fetch_sphere_pair(
        src_template, src_density,
        trg_template, trg_density,
        hemi,
        data_dir=data_dir_path,
        verbose=verbose,
    )
    return resample_surface_metric(
        metric, src_sphere_path, trg_sphere_path,
        method=method, normalize=normalize,
    )


def _fetch_sphere_pair(
    src_template: str, src_density: str,
    trg_template: str, trg_density: str,
    hemi: str,
    *,
    data_dir: Optional[Path] = None,
    verbose: int = 0,
) -> tuple[Path, Path]:
    """Fetch the ``(src, trg)`` sphere pair from templateflow.

    Within a template, both spheres are template-native. Across templates,
    ``(src registered to trg, trg)`` is tried, then
    ``(src, trg registered to src)``.
    """
    from ..datasets import fetch_surface

    # Same template: both spheres bare. Across templates, templateflow
    # ships registered spheres for one direction only (for example
    # ``tpl-fsLR_space-fsaverage`` but not ``tpl-fsaverage_space-fsLR``).
    # Try source-warped-to-target, then target-warped-to-source, and use
    # the first pair that is on disk.
    if src_template == trg_template:
        candidates = [(None, None)]
    else:
        candidates = [(trg_template, None), (None, src_template)]

    failures: list[Exception] = []
    for src_space, trg_space in candidates:
        try:
            src = _resolve_single_sphere(
                fetch_surface(
                    template=src_template, hemi=hemi,
                    suffix="sphere", density=src_density,
                    space=src_space,
                    data_dir=data_dir, verbose=verbose,
                ),
            )
            trg = _resolve_single_sphere(
                fetch_surface(
                    template=trg_template, hemi=hemi,
                    suffix="sphere", density=trg_density,
                    space=trg_space,
                    data_dir=data_dir, verbose=verbose,
                ),
            )
            return src, trg
        except FileNotFoundError as exc:
            failures.append(exc)
            continue

    raise FileNotFoundError(
        f"Templateflow has no registered sphere pair for "
        f"{src_template} <-> {trg_template}. Tried both "
        f"directions; underlying errors: "
        f"{[type(e).__name__ + ': ' + str(e)[:100] for e in failures]}"
    )


def _resolve_single_sphere(
    fetch_result: Union[Path, list[Path]],
) -> Path:
    """Return the first ``.surf.gii`` path of a surface fetch result."""
    if isinstance(fetch_result, list):
        candidates = [
            p for p in fetch_result if str(p).endswith(".surf.gii")
        ]
        if not candidates:
            raise FileNotFoundError(
                f"fetch_surface returned {len(fetch_result)} files; "
                f"none ended in .surf.gii: {fetch_result}"
            )
        return candidates[0]
    return fetch_result


__all__ = [
    "resample_metric_between",
    "resample_surface_metric",
]

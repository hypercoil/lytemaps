"""Surface-to-surface metric resampling.

Resamples a per-vertex metric from one cortical surface onto
another via spherical correspondence. Wraps
:class:`nitransforms.surface.SurfaceResampler` -- see
:mod:`._nitransforms`.

The kernel expects **registered spheres**: ``src_sphere`` and
``trg_sphere`` must be spherical projections that share the
same coordinate convention. Within-template cross-density
(fsLR-32k → fsLR-164k) uses the bare
``tpl-X_hemi-Y_den-Z_sphere.surf.gii`` from templateflow.
Cross-template (fsaverage → fsLR) uses the registered
``tpl-fsaverage_space-fsLR_hemi-Y_den-Z_sphere.surf.gii``
counterparts.

Inputs are primitive types -- ``(vertices, faces)`` tuples,
:class:`nibabel.GiftiImage`, or paths -- so lytemaps stays a
leaf in the package graph. Surface-typed sugar layers (e.g.
``hyve_neuro.resample_surface``) live downstream.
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
    """Load a sphere path; pass everything else through.

    The adapter handles the array / GiftiImage / SurfaceMesh
    coercion downstream; we only need to handle paths here.
    """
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
    """Resample ``metric`` from ``src_sphere`` to ``trg_sphere``.

    Parameters
    ----------
    metric : np.ndarray
        Source per-vertex metric of shape ``(..., n_src)``. The
        last axis is the vertex axis; leading axes are
        preserved (so a ``(T, n_src)`` time-series resamples to
        ``(T, n_trg)``, and a ``(n_src, 4)`` RGBA palette to
        ``(n_trg, 4)`` -- note the axis swap on the user's side
        for the latter case).
    src_sphere, trg_sphere : (vertices, faces) | GiftiImage | path
        The two spherical surfaces between which the metric is
        resampled. Must share a registration; see module
        docstring.
    method : {'barycentric'}
        Interpolation kernel. nitransforms 25.x ships only
        ``'barycentric'`` for surface resampling.
    normalize : {'element', 'sum', 'none'}
        nitransforms's normalisation strategy on the resample
        matrix. Default ``'element'`` -- per-vertex output
        magnitude is comparable to per-vertex input magnitude
        (the right choice for scalars, z-stats, RGBA palettes).
        ``'sum'`` preserves total integral (right for label /
        count maps). ``'none'`` skips normalisation.

    Returns
    -------
    np.ndarray
        Resampled metric, shape ``(..., n_trg)``.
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
    """Resample ``metric`` between two templateflow-resolvable surfaces.

    Convenience layer over :func:`resample_surface_metric` that
    fetches the appropriate spheres via :func:`lytemaps.datasets.fetch_surface`.

    Two paths:

    - **Same template, different densities** (e.g. fsLR-32k →
      fsLR-164k). Bare spheres are fetched at both densities;
      since they share the same registration convention,
      barycentric interpolation between them is direct.

    - **Different templates** (e.g. fsaverage → fsLR). The
      *source* sphere is fetched in the target's space via the
      registered counterpart (``tpl-fsaverage_space-fsLR_
      hemi-L_den-Z_sphere.surf.gii``). The target sphere is
      bare. This puts both spheres in the target's coordinate
      convention, where barycentric interpolation is meaningful.

    Parameters
    ----------
    metric : np.ndarray
        Source per-vertex metric, shape ``(..., n_src)``.
    src_template, trg_template : str
        Template IDs (``'fsLR'``, ``'fsaverage'``, …).
    src_density, trg_density : str
        Vertex densities (``'32k'``, ``'164k'``, …) — must match
        the templates' published densities.
    hemi : str
        ``'L'`` or ``'R'``.
    method : {'barycentric'}
        Interpolation kernel. nitransforms 25.x ships only
        barycentric for surfaces.
    normalize : {'element', 'sum', 'none'}
        Per :func:`resample_surface_metric`. Default
        ``'element'`` (correct for scalars / palettes).
    data_dir : path, optional
        Templateflow cache override. Defaults to templateflow's
        usual ``$TEMPLATEFLOW_HOME`` / ``~/.cache/templateflow``.
    verbose : int
        Templateflow fetch verbosity (default ``0`` — silent).

    Returns
    -------
    np.ndarray
        Resampled metric, shape ``(..., n_trg)``.

    Examples
    --------
    fsLR-32k → fsLR-164k (cross-density):

    >>> metric = ...  # shape (32492,)
    >>> upsampled = resample_metric_between(
    ...     metric,
    ...     src_template='fsLR', src_density='32k',
    ...     trg_template='fsLR', trg_density='164k',
    ...     hemi='L',
    ... )

    fsaverage-41k → fsLR-32k (cross-template):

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
    """Resolve the (src, trg) sphere pair via templateflow.

    For same-template, fetches bare spheres at both densities.
    For cross-template, templateflow's registered-sphere catalog
    is **asymmetric** -- it ships e.g. ``tpl-fsLR_space-fsaverage``
    but *not* ``tpl-fsaverage_space-fsLR``. We probe both
    directions and use whichever pair is on disk: either
    ``(bare src, target-in-src-space)`` or
    ``(src-in-target-space, bare trg)``.
    """
    from ..datasets import fetch_surface

    # Same template: both spheres bare. Cross-template:
    # templateflow's registered-sphere catalog is asymmetric
    # (e.g. it ships ``tpl-fsLR_space-fsaverage`` but not
    # ``tpl-fsaverage_space-fsLR``), so try both directions --
    # first source-warped-to-target, then target-warped-to-
    # source -- and use whichever pair is on disk.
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
        f"{src_template} ↔ {trg_template}. Tried both "
        f"directions; underlying errors: "
        f"{[type(e).__name__ + ': ' + str(e)[:100] for e in failures]}"
    )


def _resolve_single_sphere(
    fetch_result: Union[Path, list[Path]],
) -> Path:
    """Pick a single ``.surf.gii`` from a fetch_surface result."""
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

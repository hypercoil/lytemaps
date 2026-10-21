"""Volume-to-surface sampling.

Reads a NIfTI image and samples its voxel values at the vertex
positions of a cortical mesh, producing a 1-D (or higher)
per-vertex array. Wraps :mod:`nitransforms` for the actual
interpolation -- see :mod:`._nitransforms` for the adapter.

The public entry point is :func:`sample_volume_onto_surface`.
"""
from __future__ import annotations

import os
import warnings
from pathlib import Path
from typing import Literal, Optional, Union

import nibabel as nib
import numpy as np

from ._nitransforms import _vol2surf_via_nt


# NIFTI xform-code → coord-frame label. Same mapping
# ``hyve_neuro._gifti`` uses for GIfTI coordsys; duplicated here
# to keep lytemaps a leaf in the package graph (no hyve import).
_XFORM_CODE_TO_FRAME: dict[int, str] = {
    0: "",         # NIFTI_XFORM_UNKNOWN → caller decides
    1: "scanner",  # NIFTI_XFORM_SCANNER_ANAT
    2: "RAS",      # NIFTI_XFORM_ALIGNED_ANAT
    3: "MNI",      # NIFTI_XFORM_TALAIRACH (legacy alias for atlas-aligned)
    4: "MNI",      # NIFTI_XFORM_MNI_152
    5: "RAS",      # NIFTI_XFORM_TEMPLATE_OTHER → generic atlas
}


# RAS-aligned-mm frame aliases. ``'RAS'`` is the generic label
# (FreeSurfer native, scanner-RAS); ``'MNI'`` is the labelled-
# template flavour (fsLR, MNI152*). They share the same axis
# convention and metric units, so for the 95% case
# (fsLR Surface + MNI152 NIfTI; FreeSurfer Surface + scanner-
# RAS NIfTI) the affine between them is identity. Two surfaces
# in different *MNI flavours* (MNI305 vs MNI152NLin6Asym)
# would both be tagged ``'MNI'`` but actually need a 4x4 warp;
# without a registration step we cannot disambiguate, so
# explicit aliasing is correctness-on-the-honour-system here.
_RAS_LIKE = frozenset({"RAS", "MNI"})


def _infer_volume_frame(
    volume: nib.Nifti1Image,
) -> Optional[str]:
    """Read the NIfTI header's xform code → coord-frame label.

    Prefers the ``sform`` (typically the higher-precedence
    affine, set by registration steps); falls back to ``qform``
    if sform is unset (code 0). Returns ``None`` when neither
    affine is labelled -- the caller's explicit
    ``volume_frame`` should win in that case.

    Header reads are O(1) -- nibabel's ``get_sform(coded=True)``
    / ``get_qform(coded=True)`` do not load image data, so this
    fallback is cheap to run on every call.
    """
    try:
        _, sform_code = volume.header.get_sform(coded=True)
    except Exception:
        sform_code = 0
    if sform_code:
        return _XFORM_CODE_TO_FRAME.get(int(sform_code)) or None
    try:
        _, qform_code = volume.header.get_qform(coded=True)
    except Exception:
        qform_code = 0
    if qform_code:
        return _XFORM_CODE_TO_FRAME.get(int(qform_code)) or None
    return None


def _frames_compatible(
    volume_frame: Optional[str], surface_frame: Optional[str],
) -> bool:
    """Return True if no frame translation is needed.

    ``None`` on either side means "trust the caller." When both
    are known, they're compatible if equal *or* both fall in
    ``_RAS_LIKE``.
    """
    if volume_frame is None or surface_frame is None:
        return True
    if volume_frame == surface_frame:
        return True
    return volume_frame in _RAS_LIKE and surface_frame in _RAS_LIKE


def sample_volume_onto_surface(
    volume: Union[nib.Nifti1Image, str, os.PathLike],
    vertices: np.ndarray,
    faces: np.ndarray,
    *,
    method: Literal["nearest", "linear"] = "linear",
    volume_frame: Optional[str] = None,
    surface_frame: Optional[str] = None,
    fill_value: float = 0.0,
    mask: Optional[np.ndarray] = None,
    threshold: Optional[float] = None,
    check_frames: bool = True,
) -> np.ndarray:
    """Sample a NIfTI volume at the vertices of a cortical surface.

    Parameters
    ----------
    volume : Nifti1Image or path
        The volumetric image. Paths are coerced via :func:`nib.load`.
        3-D volumes return shape ``(N,)``; 4-D volumes return
        ``(T, N)`` — one row per timepoint along the volume's
        4th axis.
    vertices : np.ndarray
        ``(N, 3)`` array of vertex positions in
        ``surface_frame`` (or whatever frame the caller intends
        when ``surface_frame=None``).
    faces : np.ndarray
        ``(M, 3)`` integer face indices. Required by the
        underlying :class:`nitransforms.surface.SurfaceMesh`
        constructor (not used for sampling, but the mesh API
        demands them).
    method : {'nearest', 'linear'}
        Interpolation kernel — ``'nearest'`` for label volumes,
        ``'linear'`` (trilinear) for continuous values.
    volume_frame, surface_frame : str, optional
        Coordinate-frame labels. ``surface_frame=None`` means
        "trust the caller." ``volume_frame=None`` triggers an
        automatic fallback that reads the NIfTI's ``sform_code``
        (or ``qform_code`` if sform is unset) and maps it via
        :data:`_XFORM_CODE_TO_FRAME` — header reads are O(1)
        and don't materialise the image data. When both labels
        resolve and they're incompatible (and not both in the
        RAS-like alias set ``{'RAS', 'MNI'}``), this raises
        :class:`NotImplementedError` — cross-frame affine
        composition isn't yet implemented; the caller should
        re-frame the surface vertices into the volume's frame
        first. Disable the check with ``check_frames=False``.
    fill_value : float
        Returned for vertices that fall outside the volume's
        bounding box (passed through to nitransforms's ``cval``).
        Default ``0.0``.
    mask : np.ndarray, optional
        Boolean (or 0/1) mask with the volume's spatial shape;
        ``True`` (or non-zero) voxels are kept, ``False``
        voxels are zeroed before sampling. Cheap pre-filter for
        e.g. "skull-stripped data only."
    threshold : float, optional
        Convenience alternative to ``mask`` — voxels with
        absolute value ``<= threshold`` are zeroed before
        sampling. If both ``mask`` and ``threshold`` are
        supplied, ``mask`` wins and ``threshold`` is ignored.
    check_frames : bool
        Whether to enforce frame compatibility. Default
        ``True``; set to ``False`` for legacy callers that
        manage frames externally.

    Returns
    -------
    np.ndarray
        Shape ``(N,)`` for 3-D inputs, ``(T, N)`` for 4-D
        time-series inputs.

    Examples
    --------
    >>> import numpy as np, nibabel as nib
    >>> from lytemaps.resampling import sample_volume_onto_surface
    >>> arr = np.arange(125, dtype=np.float32).reshape(5, 5, 5)
    >>> vol = nib.Nifti1Image(arr, affine=np.eye(4))
    >>> verts = np.array([[1, 1, 1], [2, 3, 4]], dtype=np.float32)
    >>> faces = np.array([[0, 1, 0]], dtype=np.int32)
    >>> sample_volume_onto_surface(vol, verts, faces, method='nearest')
    array([ 31., 117.], dtype=float32)
    """
    if method not in ("nearest", "linear"):
        raise ValueError(
            f"method must be 'nearest' or 'linear'; got {method!r}."
        )
    if isinstance(volume, (str, Path, os.PathLike)):
        volume = nib.load(str(volume))
    if not isinstance(volume, nib.Nifti1Image):
        raise TypeError(
            f"volume must be a Nifti1Image or path; got "
            f"{type(volume).__name__}."
        )
    vertices = np.asarray(vertices)
    faces = np.asarray(faces)
    if vertices.ndim != 2 or vertices.shape[1] != 3:
        raise ValueError(
            f"vertices must be shape (N, 3); got {vertices.shape}."
        )
    if faces.ndim != 2 or faces.shape[1] != 3:
        raise ValueError(
            f"faces must be shape (M, 3); got {faces.shape}."
        )

    if volume_frame is None:
        volume_frame = _infer_volume_frame(volume)

    if check_frames and not _frames_compatible(volume_frame, surface_frame):
        raise NotImplementedError(
            f"Cross-frame sampling between volume_frame="
            f"{volume_frame!r} and surface_frame={surface_frame!r}"
            f" is not implemented. Re-frame the surface vertices "
            f"into the volume's frame before calling, or pass "
            f"check_frames=False to bypass the guard. (Compatible "
            f"aliases: identical labels, or both in {{'RAS', 'MNI'}}.)"
        )

    _sanity_check_frames(volume, vertices)

    # Apply mask / threshold pre-filter to the volume data.
    spatial_shape = volume.shape[:3]
    if mask is not None or threshold is not None:
        if mask is not None:
            m = np.asarray(mask, dtype=bool)
            if m.shape != spatial_shape:
                raise ValueError(
                    f"mask shape {m.shape} does not match volume "
                    f"spatial shape {spatial_shape}."
                )
        else:
            data = np.asarray(volume.dataobj)
            spatial = data[..., 0] if data.ndim == 4 else data
            m = np.abs(spatial) > float(threshold)
        masked_data = np.asarray(volume.dataobj).copy()
        if masked_data.ndim == 4:
            masked_data *= m[..., None]
        else:
            masked_data *= m
        volume = nib.Nifti1Image(masked_data, volume.affine, volume.header)

    # nitransforms's ``apply`` can't handle 4-D volumes in the
    # surface-reference path (it assertion-fails on
    # squeezed-target shape), so loop over timepoints for the
    # 4-D case.
    if len(volume.shape) == 4:
        n_t = volume.shape[3]
        rows = []
        for t in range(n_t):
            vol_t = volume.slicer[..., t]
            rows.append(
                _vol2surf_via_nt(
                    vol_t, vertices, faces,
                    method=method, fill_value=fill_value,
                )
            )
        return np.stack(rows, axis=0)
    return _vol2surf_via_nt(
        volume, vertices, faces,
        method=method, fill_value=fill_value,
    )


def _sanity_check_frames(
    volume: nib.Nifti1Image, vertices: np.ndarray,
) -> None:
    """Warn if the surface centroid is implausibly far from the volume.

    A loose seatbelt: if a caller passes vertices in metres into
    a volume whose affine is in millimetres (or vice versa), or
    samples a non-MNI surface against an MNI volume, the
    centroid will sit miles outside the volume's bounding box.
    This won't catch *every* frame mismatch but the gross ones
    are easy.
    """
    centroid = vertices.mean(axis=0)
    # Volume bbox in world coordinates.
    spatial_shape = np.asarray(volume.shape[:3], dtype=float) - 1.0
    corners_idx = np.array(
        [
            [0, 0, 0], spatial_shape,
            [spatial_shape[0], 0, 0],
            [0, spatial_shape[1], 0],
            [0, 0, spatial_shape[2]],
        ],
    )
    corners_world = nib.affines.apply_affine(volume.affine, corners_idx)
    bbox_min = corners_world.min(axis=0)
    bbox_max = corners_world.max(axis=0)
    bbox_size = bbox_max - bbox_min
    # 50% slack on each axis: the surface centroid should sit
    # within bbox_min - 0.5*size to bbox_max + 0.5*size.
    if np.any(centroid < bbox_min - 0.5 * bbox_size) or np.any(
        centroid > bbox_max + 0.5 * bbox_size
    ):
        warnings.warn(
            f"Surface centroid {tuple(centroid)} sits far outside "
            f"the volume's bounding box {tuple(bbox_min)}..."
            f"{tuple(bbox_max)}. The vertices and volume may be in "
            f"incompatible coordinate frames — most samples will "
            f"return ``fill_value``.",
            stacklevel=3,
        )


__all__ = ["sample_volume_onto_surface"]

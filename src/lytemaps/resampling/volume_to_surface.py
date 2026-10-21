"""Sampling of a NIfTI volume at the vertices of a cortical mesh.

:func:`sample_volume_onto_surface` interpolates the voxel values at the
vertex positions with nitransforms.
"""
from __future__ import annotations

import os
import warnings
from pathlib import Path
from typing import Literal, Optional, Union

import nibabel as nib
import numpy as np

from ._nitransforms import _vol2surf_via_nt


# NIFTI xform-code -> coord-frame label. Same mapping
# ``hyve_neuro._gifti`` uses for GIfTI coordsys; duplicated here
# to keep lytemaps a leaf in the package graph (no hyve import).
_XFORM_CODE_TO_FRAME: dict[int, str] = {
    0: "",         # NIFTI_XFORM_UNKNOWN -> caller decides
    1: "scanner",  # NIFTI_XFORM_SCANNER_ANAT
    2: "RAS",      # NIFTI_XFORM_ALIGNED_ANAT
    3: "MNI",      # NIFTI_XFORM_TALAIRACH (legacy alias for atlas-aligned)
    4: "MNI",      # NIFTI_XFORM_MNI_152
    5: "RAS",      # NIFTI_XFORM_TEMPLATE_OTHER -> generic atlas
}


# Frames in RAS+ millimetres. ``'RAS'`` is the generic label (FreeSurfer
# native, scanner RAS); ``'MNI'`` labels a template space (fsLR, MNI152*).
# Both share the axis convention and units: for an fsLR surface with an
# MNI152 NIfTI, or a FreeSurfer surface with a scanner-RAS NIfTI, the
# affine between them is the identity. Two MNI spaces (MNI305 and
# MNI152NLin6Asym) are both tagged ``'MNI'`` but need a 4x4 transform
# between them; without a registration step the two cannot be told apart,
# and the caller is trusted to pass matching spaces.
_RAS_LIKE = frozenset({"RAS", "MNI"})


def _infer_volume_frame(
    volume: nib.Nifti1Image,
) -> Optional[str]:
    """Return the coordinate-frame label of the NIfTI header's xform code.

    The ``sform``, usually set by registration, takes precedence; the
    ``qform`` is used when the sform code is 0. Return ``None`` when
    neither affine is labelled.

    Only the header is read; the image data are not loaded.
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

    A frame of ``None`` is compatible with any frame. Two known frames are
    compatible if they are equal or both RAS-like (``'RAS'``, ``'MNI'``).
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

    Vertex positions are taken as RAS+ world coordinates in millimetres in
    the frame of `volume`: the volume is sampled through its affine, with
    no transform between frames.

    Parameters
    ----------
    volume
        Volume, or a path to one. A 3-D volume gives one value per vertex;
        a 4-D volume gives one row per timepoint.
    vertices
        Vertex positions, ``(N, 3)``.
    faces
        Triangle vertex indices, ``(M, 3)``. They are required to build the
        nitransforms mesh and do not affect the samples.
    method
        ``'nearest'`` for label volumes, ``'linear'`` (trilinear) for
        continuous values.
    volume_frame, surface_frame
        Coordinate-frame labels, such as ``'RAS'`` or ``'MNI'``. A
        `surface_frame` of ``None`` is compatible with any frame. A
        `volume_frame` of ``None`` is read from the NIfTI header: the
        ``sform_code``, or the ``qform_code`` if the sform code is 0
        (``1`` maps to ``'scanner'``; ``2`` aligned and ``5`` other
        template to ``'RAS'``; ``3`` Talairach and ``4`` MNI152 to
        ``'MNI'``; ``0`` to ``None``).
        Two known frames are compatible if they are equal or both in
        ``{'RAS', 'MNI'}``.
    fill_value
        Value of vertices outside the bounding box of the volume.
    mask
        Mask with the spatial shape of `volume`; voxels where `mask` is
        false or zero are set to zero before sampling.
    threshold
        Voxels with absolute value ``<= threshold`` are set to zero before
        sampling. For a 4-D volume the mask is computed from the first
        timepoint. Ignored if `mask` is given.
    check_frames
        If False, frame compatibility is not checked.

    Returns
    -------
    np.ndarray
        Samples, ``(N,)`` for a 3-D volume and ``(T, N)`` for a 4-D one.

    Raises
    ------
    ValueError
        If `method` is not ``'nearest'`` or ``'linear'``, if `vertices`
        or `faces` is not of shape ``(*, 3)``, or if `mask` does not
        match the spatial shape of `volume`.
    TypeError
        If `volume` is not a ``Nifti1Image`` or a path.
    NotImplementedError
        If `check_frames` and the frames are incompatible. Transform the
        vertices into the frame of the volume first.

    Warns
    -----
    UserWarning
        If the centroid of `vertices` lies outside the bounding box of the
        volume enlarged by half its size on each axis, which indicates
        mismatched frames or units.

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

    # nitransforms's ``apply`` fails an assertion on the squeezed target
    # shape for a 4-D volume with a surface reference; sample each
    # timepoint separately.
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
    """Warn if the surface centroid is far outside the volume.

    The check catches gross frame mismatches only: vertices in metres
    against an affine in millimetres, or a non-MNI surface against an MNI
    volume.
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
            f"incompatible coordinate frames -- most samples will "
            f"return ``fill_value``.",
            stacklevel=3,
        )


__all__ = ["sample_volume_onto_surface"]

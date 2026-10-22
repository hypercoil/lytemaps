# -*- coding: utf-8 -*-
"""Transformation of brain maps between template spaces.

- ``mni152_to_<space>`` projects an MNI152 volume to the CIVET, fsaverage
  or fsLR surface by registration fusion.
- ``<space>_to_<space>`` resamples surface data between the CIVET,
  fsaverage and fsLR surfaces, or between densities of one of them, with
  Connectome Workbench (``wb_command`` on the ``PATH``).

The atlases and registration-fusion files are downloaded on first use.
"""

import os
from pathlib import Path
from typing import (
    Literal,
    Optional,
    Sequence,
    Tuple,
    Union,
)

import nibabel as nib
import numpy as np
from scipy.interpolate import (
    LinearNDInterpolator,
    NearestNDInterpolator,
    interpn,
)

from .datasets import (
    ALIAS,
    DENSITIES,
    fetch_atlas,
    fetch_regfusion,
    get_atlas_dir,
)
from .images import construct_shape_gii, load_data, load_gifti, load_nifti
from .utils import Tensor, get_coor, run, tmpname

METRICRESAMPLE = 'wb_command -metric-resample {metric} {src} {trg} ' \
                 'ADAP_BARY_AREA {out} -area-metrics {srcarea} {trgarea} ' \
                 '-current-roi {srcmask}'
"""``wb_command`` template that resamples a metric between spheres.

The resampling is adaptive barycentric, area-weighted, and restricted to
the source medial-wall mask.
"""
LABELRESAMPLE = 'wb_command -label-resample {metric} {src} {trg} ' \
                'ADAP_BARY_AREA {out} -area-metrics {srcarea} {trgarea} ' \
                '-current-roi {srcmask}'
"""``wb_command`` template that resamples a label file between spheres.

The options are those of :data:`METRICRESAMPLE`.
"""
MASKSURF = 'wb_command -metric-mask {out} {trgmask} {out}'
"""``wb_command`` template that masks `out` with the target medial wall."""
SURFFMT = 'tpl-{space}{trg}_den-{den}_hemi-{hemi}_sphere.surf.gii'
"""Filename template of the sphere of `space`.

`trg` is ``''``, or ``_space-<space>`` for the sphere of `space` registered
to another space.
"""
VAFMT = 'tpl-{space}_den-{den}_hemi-{hemi}_desc-vaavg_midthickness.shape.gii'
"""Filename template of the average vertex area of `space`."""
MLFMT = 'tpl-{space}_den-{den}_hemi-{hemi}_desc-nomedialwall_dparc.label.gii'
"""Filename template of the medial-wall mask of `space`."""
DENSITY_MAP = {
    642: '1k', 2562: '3k', 4002: '4k', 7842: '8k', 10242: '10k',
    32492: '32k', 40962: '41k', 163842: '164k'
}
"""Density label of each standard vertex count of one hemisphere."""


def _estimate_density(data, hemi=None):
    """Infer the standard density of each surface map in `data`.

    Parameters
    ----------
    data
        Maps: each a density string, which is returned as is, or a path or
        image, or a ``(L, R)`` tuple of them.
    hemi
        Hemisphere of maps given as single images.

    Returns
    -------
    tuple of str
        Density of each map (``'32k'``, ...).

    Raises
    ------
    ValueError
        If the two hemispheres of a map differ in vertex count, or a vertex
        count is not standard.
    """

    densities = tuple()
    for img in data:
        # if `img` is actually just a density string then return that!
        if img in DENSITY_MAP.values():
            densities += (img,)
            continue

        # we expect `img` here to actually be a tuple-of-str (L/R hemisphere)
        # if not, hemi is required
        img, hemi = zip(*_check_hemi(img, hemi))

        # confirm that both entries in `img` (if a tuple) have same density
        n_vert = [len(load_data(d)) for d in img]
        if not all(n == n_vert[0] for n in n_vert):
            raise ValueError('Provided data have different resolutions across '
                             'hemispheres?')
        else:
            n_vert = n_vert[0]

        # get string-abbreviated density for data
        density = DENSITY_MAP.get(n_vert)
        if density is None:
            raise ValueError('Provided data resolution is non-standard. '
                             f'Number of vertices estimated in data: {n_vert}')
        densities += (density,)

    return densities


def _regfusion_project(
    data: Tensor,
    ras: Tensor,
    affine: Tensor,
    method: Literal['linear', 'nearest'] = 'linear',
    mask: Optional[Tensor] = None,
    threshold: Optional[Union[float, int]] = None,
) -> nib.GiftiImage:
    """Interpolate the volume `data` at the MNI152 positions `ras`.

    Parameters
    ----------
    data
        Volume, ``(X, Y, Z)`` or ``(X, Y, Z, V)``.
    ras
        MNI152 positions of the surface vertices, ``(N, 3)``.
    affine
        Voxel-to-world affine of `data`, ``(4, 4)``.
    method
        ``'linear'`` or ``'nearest'``.
    mask
        Mask of the voxels to interpolate from, ``(X, Y, Z)``; the vertices are
        then interpolated from the masked voxels only, so that the voxels
        outside the mask (zeros) do not leak onto the surface. For 3-D data
        only.
    threshold
        If `mask` is None, the voxels above `threshold` are interpolated from.
        For 3-D data only.

    Returns
    -------
    nib.GiftiImage
        Values at the vertices, ``(N,)`` or ``(N, V)``.

    Raises
    ------
    ValueError
        If `method` is not valid and a mask or threshold is given.
    """

    data, ras, affine = np.asarray(data), np.asarray(ras), np.asarray(affine)
    coords = nib.affines.apply_affine(np.linalg.inv(affine), ras)
    volgrid = [range(data.shape[i]) for i in range(3)]
    if data.ndim == 3:
        if threshold is None and mask is None:
            projected = interpn(volgrid, data, coords, method=method)
        else:
            values, points = get_coor(
                data,
                affine,
                mask=mask,
                threshold=threshold,
            )
            if method == 'linear':
                projected = LinearNDInterpolator(points, values)(coords)
            elif method == 'nearest':
                projected = NearestNDInterpolator(points, values)(coords)
            else:
                raise ValueError(f'Unknown method: {method}')
    elif data.ndim == 4:
        projected = np.column_stack([
            interpn(volgrid, data[..., n], coords, method=method)
            for n in range(data.shape[-1])
        ])

    return construct_shape_gii(projected.squeeze())


def _vol_to_surf(
    img: Union[nib.Nifti1Image, os.PathLike, str],
    space: str,
    density: str,
    method: Literal['linear', 'nearest'] = 'linear',
    mask: Optional[Tensor] = None,
    threshold: Optional[Union[float, int]] = None,
) -> Sequence[Tuple[nib.GiftiImage, nib.GiftiImage]]:
    """Project the MNI152 volume `img` to the surface of `space` at `density`.

    Parameters
    ----------
    img
        Volume in MNI152 space.
    space
        Surface space or its alias.
    density
        Density of the surface.
    method
        ``'linear'`` or ``'nearest'``.
    mask, threshold
        As in :func:`_regfusion_project`.

    Returns
    -------
    tuple of nib.GiftiImage
        `img` on the left and right hemispheres.

    Raises
    ------
    ValueError
        If `space`, `density` or `method` is not valid.
    """

    space = ALIAS.get(space, space)
    if space not in DENSITIES:
        raise ValueError(f'Invalid space argument: {space}')
    if density not in DENSITIES[space]:
        raise ValueError(f'Invalid density for {space} space: {density}')
    if method not in ('nearest', 'linear'):
        raise ValueError('Invalid method argument: {method}')

    img = load_nifti(img)
    out = ()
    for ras in fetch_regfusion(space)[density]:
        out += (
            _regfusion_project(
                img.get_fdata(),
                np.loadtxt(ras),
                img.affine,
                method=method,
                mask=mask,
                threshold=threshold,
            ),)

    return out


def mni152_to_civet(img, civet_density='41k', method='linear'):
    """Project `img` from MNI152 to the CIVET surface.

    Registration fusion maps each vertex of the surface to an MNI152
    position, at which `img` is interpolated.

    Parameters
    ----------
    img
        Volume in MNI152 space: a path or ``nib.Nifti1Image``.
    civet_density
        Density of the CIVET surface: ``'41k'``.
    method
        ``'linear'``, or ``'nearest'`` for label images.

    Returns
    -------
    tuple of nib.GiftiImage
        `img` on the left and right hemispheres.

    Raises
    ------
    NotImplementedError
        If `civet_density` is ``'164k'``.
    ValueError
        If `civet_density` or `method` is not valid.
    """

    if civet_density == '164k':
        raise NotImplementedError('Cannot perform registration fusion to '
                                  'CIVET 164k space yet.')

    return _vol_to_surf(img, 'civet', civet_density, method)


def mni152_to_fsaverage(
    img: Union[nib.Nifti1Image, os.PathLike, str],
    fsavg_density: Literal['3k', '10k', '41k', '164k'] = '41k',
    method: Literal['linear', 'nearest'] = 'linear',
    mask: Optional[Tensor] = None,
    threshold: Optional[Union[float, int]] = None,
) -> Tuple[nib.GiftiImage, nib.GiftiImage]:
    """Project `img` from MNI152 to the fsaverage surface.

    Registration fusion maps each vertex of the surface to an MNI152
    position, at which `img` is interpolated.

    Parameters
    ----------
    img
        Volume in MNI152 space: a path or ``nib.Nifti1Image``.
    fsavg_density
        Density of the fsaverage surface:
        ``'3k'``, ``'10k'``, ``'41k'`` or ``'164k'``.
    method
        ``'linear'``, or ``'nearest'`` for label images.
    mask
        Mask of the voxels to interpolate from, ``(X, Y, Z)``; for a 3-D
        volume only.
    threshold
        If `mask` is None, the voxels above `threshold` are interpolated from;
        for a 3-D volume only.

    Returns
    -------
    tuple of nib.GiftiImage
        `img` on the left and right hemispheres.

    Raises
    ------
    ValueError
        If `fsavg_density` or `method` is not valid.
    """

    return _vol_to_surf(
        img,
        'fsaverage',
        fsavg_density,
        method=method,
        mask=mask,
        threshold=threshold,
    )


def mni152_to_fslr(
    img: Union[nib.Nifti1Image, os.PathLike, str],
    fslr_density: Literal['32k', '164k'] = '32k',
    method: Literal['linear', 'nearest'] = 'linear',
    mask: Optional[Tensor] = None,
    threshold: Optional[Union[float, int]] = None,
) -> Tuple[nib.GiftiImage, nib.GiftiImage]:
    """Project `img` from MNI152 to the fsLR surface.

    Registration fusion maps each vertex of the surface to an MNI152
    position, at which `img` is interpolated.

    Parameters
    ----------
    img
        Volume in MNI152 space: a path or ``nib.Nifti1Image``.
    fslr_density
        Density of the fsLR surface:
        ``'32k'`` or ``'164k'``.
    method
        ``'linear'``, or ``'nearest'`` for label images.
    mask
        Mask of the voxels to interpolate from, ``(X, Y, Z)``; for a 3-D
        volume only.
    threshold
        If `mask` is None, the voxels above `threshold` are interpolated from;
        for a 3-D volume only.

    Returns
    -------
    tuple of nib.GiftiImage
        `img` on the left and right hemispheres.

    Raises
    ------
    NotImplementedError
        If `fslr_density` is ``'4k'`` or ``'8k'``.
    ValueError
        If `fslr_density` or `method` is not valid.
    """

    if fslr_density in ('4k', '8k'):
        raise NotImplementedError('Cannot perform registration fusion to '
                                  f'fsLR {fslr_density} space yet.')

    return _vol_to_surf(
        img,
        'fsLR',
        fslr_density,
        method=method,
        mask=mask,
        threshold=threshold,
    )


def _check_hemi(data, hemi):
    """Pair each map in `data` with its hemisphere.

    Parameters
    ----------
    data
        A map, or a tuple of maps.
    hemi
        Hemisphere, or tuple of hemispheres, of `data`; ``('L', 'R')`` if
        None.

    Returns
    -------
    zip
        ``(map, hemisphere)`` pairs.

    Raises
    ------
    ValueError
        If `data` is a single map and `hemi` is None, or a hemisphere is not
        ``'L'`` or ``'R'``.
    """

    if isinstance(data, (str, os.PathLike)) or not hasattr(data, '__len__'):
        data = (data,)
    if len(data) == 1 and hemi is None:
        raise ValueError('Must specify `hemi` when only 1 data file supplied')
    if hemi is not None and isinstance(hemi, str) and hemi not in ('L', 'R'):
        raise ValueError(f'Invalid hemisphere designation: {hemi}')
    elif hemi is not None and isinstance(hemi, str):
        hemi = (hemi,)
    elif hemi is not None and any(h not in ('L', 'R') for h in hemi):
        raise ValueError(f'Invalid hemisphere designations: {hemi}')
    elif hemi is None:
        hemi = ('L', 'R')

    return zip(data, hemi)


def _surf_to_surf(data, srcparams, trgparams, method='linear', hemi=None):
    """Resample surface `data` between spaces or densities with ``wb_command``.

    Parameters
    ----------
    data
        A map, or a ``(L, R)`` tuple of maps; paths or ``nib.GiftiImage``.
    srcparams, trgparams
        Source and target surfaces, with the keys ``space``, ``den`` and
        ``trg`` (the ``_space-<space>`` part of the registered sphere's
        filename, or ``''``).
    method
        ``'linear'``, or ``'nearest'`` for label images.
    hemi
        Hemisphere of `data` given as a single map.

    Returns
    -------
    tuple of nib.GiftiImage
        The resampled maps; the loaded `data` if source and target are equal.

    Raises
    ------
    ValueError
        If `method` or a density is not valid.
    KeyError
        If `srcparams` or `trgparams` lacks a key.
    """

    methods = ('nearest', 'linear')
    if method not in methods:
        raise ValueError(f'Invalid method: {method}. Must be one of {methods}')

    keys = ('space', 'den', 'trg')
    for key in keys:
        if key not in srcparams:
            raise KeyError(f'srcparams missing key: {key}')
        if key not in trgparams:
            raise KeyError(f'trgparams missing key: {key}')

    for val in (srcparams, trgparams):
        space, den = val['space'], val['den']
        if den not in DENSITIES[space]:
            raise ValueError(f'Invalid density for {space} space: {den}')

    # if our source and target are identical just return the loaded data
    if srcparams == trgparams:
        data, _ = zip(*_check_hemi(data, hemi))
        return tuple(load_gifti(d) for d in data)

    # get required atlas / templates for transforming between spaces
    for atl in (srcparams, trgparams):
        fetch_atlas(atl['space'], atl['den'])
    srcdir = get_atlas_dir(srcparams['space'])
    trgdir = get_atlas_dir(trgparams['space'])

    resampled = ()
    func = METRICRESAMPLE if method == 'linear' else LABELRESAMPLE
    for img, hemi in _check_hemi(data, hemi):
        srcparams['hemi'] = trgparams['hemi'] = hemi
        try:
            img = Path(img).resolve()
            tmpimg = None
        except TypeError:
            tmpimg = tmpname(suffix='.gii')
            nib.save(img, tmpimg)
            img = Path(tmpimg).resolve()
        params = dict(
            metric=img,
            out=tmpname('.func.gii'),
            src=srcdir / SURFFMT.format(**srcparams),
            trg=trgdir / SURFFMT.format(**trgparams),
            srcarea=srcdir / VAFMT.format(**srcparams),
            trgarea=trgdir / VAFMT.format(**trgparams),
            srcmask=srcdir / MLFMT.format(**srcparams),
            trgmask=trgdir / MLFMT.format(**trgparams)
        )
        for fn in (func, MASKSURF):
            run(fn.format(**params), quiet=True)
        resampled += (construct_shape_gii(load_data(params['out'])),)
        params['out'].unlink()
        if tmpimg is not None:
            tmpimg.unlink()

    return resampled


def civet_to_fslr(data, target_density='32k', hemi=None, method='linear'):
    """Resample `data` from the CIVET to the fsLR surface.

    The density of `data` is inferred from its vertex count. Resampling is
    done with Connectome Workbench (``wb_command -metric-resample``, or
    ``-label-resample`` for ``'nearest'``), by adaptive barycentric
    interpolation weighted by vertex area, and the medial wall is masked.

    Parameters
    ----------
    data
        CIVET data: a path or ``nib.GiftiImage``, or a ``(L, R)`` tuple of
        them.
    target_density
        Density of the fsLR surface:
        ``'4k'``, ``'8k'``, ``'32k'`` or ``'164k'``.
    hemi
        Hemisphere, ``'L'`` or ``'R'``, of `data` given as a single image.
    method
        ``'linear'``, or ``'nearest'`` for label images.

    Returns
    -------
    tuple of nib.GiftiImage
        The resampled data, one image per hemisphere.

    Raises
    ------
    ValueError
        If a density is not valid, the density of `data` is not standard,
        `hemi` is missing for a single image, or `method` is not valid.
    subprocess.SubprocessError
        If ``wb_command`` fails.
    """

    density, = _estimate_density((data,), hemi=hemi)
    srcparams = dict(space='civet', den=density, trg='_space-fsLR')
    trgparams = dict(space='fsLR', den=target_density, trg='')
    return _surf_to_surf(data, srcparams, trgparams, method, hemi)


def fslr_to_civet(data, target_density='41k', hemi=None, method='linear'):
    """Resample `data` from the fsLR to the CIVET surface.

    The density of `data` is inferred from its vertex count. Resampling is
    done with Connectome Workbench (``wb_command -metric-resample``, or
    ``-label-resample`` for ``'nearest'``), by adaptive barycentric
    interpolation weighted by vertex area, and the medial wall is masked.

    Parameters
    ----------
    data
        fsLR data: a path or ``nib.GiftiImage``, or a ``(L, R)`` tuple of
        them.
    target_density
        Density of the CIVET surface:
        ``'41k'`` or ``'164k'``.
    hemi
        Hemisphere, ``'L'`` or ``'R'``, of `data` given as a single image.
    method
        ``'linear'``, or ``'nearest'`` for label images.

    Returns
    -------
    tuple of nib.GiftiImage
        The resampled data, one image per hemisphere.

    Raises
    ------
    ValueError
        If a density is not valid, the density of `data` is not standard,
        `hemi` is missing for a single image, or `method` is not valid.
    subprocess.SubprocessError
        If ``wb_command`` fails.
    """

    density, = _estimate_density((data,), hemi=hemi)
    srcparams = dict(space='fsLR', den=density, trg='')
    trgparams = dict(space='civet', den=target_density, trg='_space-fsLR')
    return _surf_to_surf(data, srcparams, trgparams, method, hemi)


def civet_to_fsaverage(data, target_density='41k', hemi=None, method='linear'):
    """Resample `data` from the CIVET to the fsaverage surface.

    The density of `data` is inferred from its vertex count. Resampling is
    done with Connectome Workbench (``wb_command -metric-resample``, or
    ``-label-resample`` for ``'nearest'``), by adaptive barycentric
    interpolation weighted by vertex area, and the medial wall is masked.

    Parameters
    ----------
    data
        CIVET data: a path or ``nib.GiftiImage``, or a ``(L, R)`` tuple of
        them.
    target_density
        Density of the fsaverage surface:
        ``'3k'``, ``'10k'``, ``'41k'`` or ``'164k'``.
    hemi
        Hemisphere, ``'L'`` or ``'R'``, of `data` given as a single image.
    method
        ``'linear'``, or ``'nearest'`` for label images.

    Returns
    -------
    tuple of nib.GiftiImage
        The resampled data, one image per hemisphere.

    Raises
    ------
    ValueError
        If a density is not valid, the density of `data` is not standard,
        `hemi` is missing for a single image, or `method` is not valid.
    subprocess.SubprocessError
        If ``wb_command`` fails.
    """

    density, = _estimate_density((data,), hemi=hemi)
    srcparams = dict(space='civet', den=density, trg='_space-fsaverage')
    trgparams = dict(space='fsaverage', den=target_density, trg='')
    return _surf_to_surf(data, srcparams, trgparams, method, hemi)


def fsaverage_to_civet(data, target_density='41k', hemi=None, method='linear'):
    """Resample `data` from the fsaverage to the CIVET surface.

    The density of `data` is inferred from its vertex count. Resampling is
    done with Connectome Workbench (``wb_command -metric-resample``, or
    ``-label-resample`` for ``'nearest'``), by adaptive barycentric
    interpolation weighted by vertex area, and the medial wall is masked.

    Parameters
    ----------
    data
        fsaverage data: a path or ``nib.GiftiImage``, or a ``(L, R)`` tuple of
        them.
    target_density
        Density of the CIVET surface:
        ``'41k'`` or ``'164k'``.
    hemi
        Hemisphere, ``'L'`` or ``'R'``, of `data` given as a single image.
    method
        ``'linear'``, or ``'nearest'`` for label images.

    Returns
    -------
    tuple of nib.GiftiImage
        The resampled data, one image per hemisphere.

    Raises
    ------
    ValueError
        If a density is not valid, the density of `data` is not standard,
        `hemi` is missing for a single image, or `method` is not valid.
    subprocess.SubprocessError
        If ``wb_command`` fails.
    """

    density, = _estimate_density((data,), hemi=hemi)
    srcparams = dict(space='fsaverage', den=density, trg='')
    trgparams = dict(space='civet', den=target_density, trg='_space-fsaverage')
    return _surf_to_surf(data, srcparams, trgparams, method, hemi)


def fslr_to_fsaverage(data, target_density='41k', hemi=None, method='linear'):
    """Resample `data` from the fsLR to the fsaverage surface.

    The density of `data` is inferred from its vertex count. Resampling is
    done with Connectome Workbench (``wb_command -metric-resample``, or
    ``-label-resample`` for ``'nearest'``), by adaptive barycentric
    interpolation weighted by vertex area, and the medial wall is masked.

    Parameters
    ----------
    data
        fsLR data: a path or ``nib.GiftiImage``, or a ``(L, R)`` tuple of
        them.
    target_density
        Density of the fsaverage surface:
        ``'3k'``, ``'10k'``, ``'41k'`` or ``'164k'``.
    hemi
        Hemisphere, ``'L'`` or ``'R'``, of `data` given as a single image.
    method
        ``'linear'``, or ``'nearest'`` for label images.

    Returns
    -------
    tuple of nib.GiftiImage
        The resampled data, one image per hemisphere.

    Raises
    ------
    ValueError
        If a density is not valid, the density of `data` is not standard,
        `hemi` is missing for a single image, or `method` is not valid.
    subprocess.SubprocessError
        If ``wb_command`` fails.
    """

    density, = _estimate_density((data,), hemi=hemi)
    srcparams = dict(space='fsLR', den=density, trg='_space-fsaverage')
    trgparams = dict(space='fsaverage', den=target_density, trg='')
    return _surf_to_surf(data, srcparams, trgparams, method, hemi)


def fsaverage_to_fslr(data, target_density='32k', hemi=None, method='linear'):
    """Resample `data` from the fsaverage to the fsLR surface.

    The density of `data` is inferred from its vertex count. Resampling is
    done with Connectome Workbench (``wb_command -metric-resample``, or
    ``-label-resample`` for ``'nearest'``), by adaptive barycentric
    interpolation weighted by vertex area, and the medial wall is masked.

    Parameters
    ----------
    data
        fsaverage data: a path or ``nib.GiftiImage``, or a ``(L, R)`` tuple of
        them.
    target_density
        Density of the fsLR surface:
        ``'4k'``, ``'8k'``, ``'32k'`` or ``'164k'``.
    hemi
        Hemisphere, ``'L'`` or ``'R'``, of `data` given as a single image.
    method
        ``'linear'``, or ``'nearest'`` for label images.

    Returns
    -------
    tuple of nib.GiftiImage
        The resampled data, one image per hemisphere.

    Raises
    ------
    ValueError
        If a density is not valid, the density of `data` is not standard,
        `hemi` is missing for a single image, or `method` is not valid.
    subprocess.SubprocessError
        If ``wb_command`` fails.
    """

    density, = _estimate_density((data,), hemi=hemi)
    srcparams = dict(space='fsaverage', den=density, trg='')
    trgparams = dict(space='fsLR', den=target_density, trg='_space-fsaverage')
    return _surf_to_surf(data, srcparams, trgparams, method, hemi)


def civet_to_civet(data, target_density='41k', hemi=None, method='linear'):
    """Resample `data` on the CIVET surface to another density.

    The density of `data` is inferred from its vertex count. Resampling is
    done with Connectome Workbench (``wb_command -metric-resample``, or
    ``-label-resample`` for ``'nearest'``), by adaptive barycentric
    interpolation weighted by vertex area, and the medial wall is masked.

    Parameters
    ----------
    data
        CIVET data: a path or ``nib.GiftiImage``, or a ``(L, R)`` tuple of
        them.
    target_density
        Density of the CIVET surface:
        ``'41k'`` or ``'164k'``.
    hemi
        Hemisphere, ``'L'`` or ``'R'``, of `data` given as a single image.
    method
        ``'linear'``, or ``'nearest'`` for label images.

    Returns
    -------
    tuple of nib.GiftiImage
        The resampled data, one image per hemisphere.

    Raises
    ------
    ValueError
        If a density is not valid, the density of `data` is not standard,
        `hemi` is missing for a single image, or `method` is not valid.
    subprocess.SubprocessError
        If ``wb_command`` fails.
    """

    density, = _estimate_density((data,), hemi=hemi)
    srcparams = dict(space='civet', den=density, trg='')
    trgparams = dict(space='civet', den=target_density, trg='')
    return _surf_to_surf(data, srcparams, trgparams, method, hemi)


def fslr_to_fslr(data, target_density='32k', hemi=None, method='linear'):
    """Resample `data` on the fsLR surface to another density.

    The density of `data` is inferred from its vertex count. Resampling is
    done with Connectome Workbench (``wb_command -metric-resample``, or
    ``-label-resample`` for ``'nearest'``), by adaptive barycentric
    interpolation weighted by vertex area, and the medial wall is masked.

    Parameters
    ----------
    data
        fsLR data: a path or ``nib.GiftiImage``, or a ``(L, R)`` tuple of
        them.
    target_density
        Density of the fsLR surface:
        ``'4k'``, ``'8k'``, ``'32k'`` or ``'164k'``.
    hemi
        Hemisphere, ``'L'`` or ``'R'``, of `data` given as a single image.
    method
        ``'linear'``, or ``'nearest'`` for label images.

    Returns
    -------
    tuple of nib.GiftiImage
        The resampled data, one image per hemisphere.

    Raises
    ------
    ValueError
        If a density is not valid, the density of `data` is not standard,
        `hemi` is missing for a single image, or `method` is not valid.
    subprocess.SubprocessError
        If ``wb_command`` fails.
    """

    density, = _estimate_density((data,), hemi=hemi)
    srcparams = dict(space='fsLR', den=density, trg='')
    trgparams = dict(space='fsLR', den=target_density, trg='')
    return _surf_to_surf(data, srcparams, trgparams, method, hemi)


def fsaverage_to_fsaverage(data, target_density='41k', hemi=None,
                           method='linear'):
    """Resample `data` on the fsaverage surface to another density.

    The density of `data` is inferred from its vertex count. Resampling is
    done with Connectome Workbench (``wb_command -metric-resample``, or
    ``-label-resample`` for ``'nearest'``), by adaptive barycentric
    interpolation weighted by vertex area, and the medial wall is masked.

    Parameters
    ----------
    data
        fsaverage data: a path or ``nib.GiftiImage``, or a ``(L, R)`` tuple of
        them.
    target_density
        Density of the fsaverage surface:
        ``'3k'``, ``'10k'``, ``'41k'`` or ``'164k'``.
    hemi
        Hemisphere, ``'L'`` or ``'R'``, of `data` given as a single image.
    method
        ``'linear'``, or ``'nearest'`` for label images.

    Returns
    -------
    tuple of nib.GiftiImage
        The resampled data, one image per hemisphere.

    Raises
    ------
    ValueError
        If a density is not valid, the density of `data` is not standard,
        `hemi` is missing for a single image, or `method` is not valid.
    subprocess.SubprocessError
        If ``wb_command`` fails.
    """

    density, = _estimate_density((data,), hemi=hemi)
    srcparams = dict(space='fsaverage', den=density, trg='')
    trgparams = dict(space='fsaverage', den=target_density, trg='')
    return _surf_to_surf(data, srcparams, trgparams, method, hemi)

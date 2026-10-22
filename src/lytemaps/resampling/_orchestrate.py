# -*- coding: utf-8 -*-
"""Resampling of a pair of brain maps to a common space."""

import nibabel as nib
import numpy as np

from .. import transforms
from ..datasets import ALIAS, DENSITIES
from ..images import load_gifti, load_nifti

_resampling_docs = dict(
    resample_in="""\
src, trg
    Maps to resample: paths or images, or for surface data a ``(L, R)``
    tuple of them.
src_space, trg_space
    Template spaces of `src` and `trg` (``'MNI152'``, ``'fsaverage'``,
    ``'fsLR'``, ``'civet'``).
method
    ``'linear'``, or ``'nearest'`` for label images.\
""",
    hemi="""\
hemi
    Hemisphere, ``'L'`` or ``'R'``, of surface data given as a single image
    rather than a ``(L, R)`` tuple.\
""",
    resample_out="""\
src, trg
    The resampled maps, as tuples of ``nib.GiftiImage``.\
"""
)


def downsample_only(src, trg, src_space, trg_space, method='linear',
                    hemi=None):
    src_den, trg_den = transforms._estimate_density((src, trg), hemi)
    src_num, trg_num = int(src_den[:-1]), int(trg_den[:-1])
    src_space, trg_space = src_space.lower(), trg_space.lower()

    if src_num >= trg_num:  # resample to `trg`
        func = getattr(transforms, f'{src_space}_to_{trg_space}')
        src = func(src, trg_den, hemi=hemi, method=method)
    elif src_num < trg_num:  # resample to `src`
        func = getattr(transforms, f'{trg_space}_to_{src_space}')
        trg = func(trg, src_den, hemi=hemi, method=method)

    return src, trg


downsample_only.__doc__ = """\
Resample `src` and `trg` to the lower of their two densities.

The map of higher density is resampled to the space and density of the
other, so that neither is upsampled; at equal density `src` is resampled.

Parameters
----------
{resample_in}
{hemi}

Returns
-------
{resample_out}
""".format(**_resampling_docs)


def transform_to_src(src, trg, src_space, trg_space, method='linear',
                     hemi=None):
    src_den, trg_den = transforms._estimate_density((src, trg), hemi)

    func = getattr(transforms, f'{trg_space.lower()}_to_{src_space.lower()}')
    trg = func(trg, src_den, hemi=hemi, method=method)

    return src, trg


transform_to_src.__doc__ = """\
Resample `trg` to the space and density of `src`.

Parameters
----------
{resample_in}
{hemi}

Returns
-------
{resample_out}
""".format(**_resampling_docs)


def transform_to_trg(src, trg, src_space, trg_space, hemi=None,
                     method='linear'):
    src_den, trg_den = transforms._estimate_density((src, trg), hemi)

    func = getattr(transforms, f'{src_space.lower()}_to_{trg_space.lower()}')
    src = func(src, trg_den, hemi=hemi, method=method)

    return src, trg


transform_to_trg.__doc__ = """\
Resample `src` to the space and density of `trg`.

Parameters
----------
{resample_in}
{hemi}

Returns
-------
{resample_out}
""".format(**_resampling_docs)


def transform_to_alt(src, trg, src_space, trg_space, method='linear',
                     hemi=None, alt_space='fsaverage', alt_density='41k'):
    src, _ = transform_to_trg(src, alt_density, src_space, alt_space,
                              hemi=hemi, method=method)
    trg, _ = transform_to_trg(trg, alt_density, trg_space, alt_space,
                              hemi=hemi, method=method)

    return src, trg


transform_to_alt.__doc__ = """\
Resample `src` and `trg` to `alt_space` at `alt_density`.

Parameters
----------
{resample_in}
{hemi}
alt_space
    Target space, ``'fsaverage'``, ``'fsLR'`` or ``'civet'``.
alt_density
    Target density, one valid for `alt_space`.

Returns
-------
{resample_out}
""".format(**_resampling_docs)


def mni_transform(src, trg, src_space, trg_space, method='linear', hemi=None):
    if src_space != 'MNI152':
        raise ValueError('Cannot perform MNI transformation when src_space is '
                         f'not "MNI152." Received: {src_space}.')
    trg_den = trg
    if trg_space != 'MNI152':
        trg_den, = transforms._estimate_density((trg_den,), hemi)
    func = getattr(transforms, f'mni152_to_{trg_space.lower()}')
    src = func(src, trg_den, method=method)

    return src, trg


mni_transform.__doc__ = """\
Project `src` from MNI152 to the space and density of `trg`.

Parameters
----------
{resample_in}
hemi
    Hemisphere, ``'L'`` or ``'R'``, of `trg` if it is surface data given
    as a single image.

Returns
-------
src, trg
    The projected `src` and `trg`, unchanged.

Raises
------
ValueError
    If `src_space` is not ``'MNI152'``.
""".format(**_resampling_docs)


def _check_altspec(spec):
    """Check that `spec` is a valid ``(space, density)`` pair.

    Parameters
    ----------
    spec
        ``(space, density)``; `space` can be an alias.

    Returns
    -------
    tuple of str
        ``(space, density)``, with the alias of `space` resolved.

    Raises
    ------
    ValueError
        If `spec` is not a pair, or `density` is not valid for `space`.
    """

    invalid_spec = spec is None or len(spec) != 2
    if not invalid_spec:
        space, den = spec
        space = ALIAS.get(space, space)
        valid = DENSITIES.get(space)
        invalid_spec = valid is None or den not in valid
    if invalid_spec:
        raise ValueError('Must provide valid alternative specification of '
                         f'format (space, density). Received: {spec}')

    return (space, den)


def resample_images(src, trg, src_space, trg_space, method='linear',
                    hemi=None, resampling='downsample_only', alt_spec=None):

    resamplings = ('downsample_only', 'transform_to_src', 'transform_to_trg',
                   'transform_to_alt')
    if resampling not in resamplings:
        raise ValueError(f'Invalid method: {resampling}')

    src_space = ALIAS.get(src_space, src_space)
    trg_space = ALIAS.get(trg_space, trg_space)

    # MNI152 volumes can be resampled only to MNI152 or projected to a surface
    opts, err = {}, None
    if resampling == 'transform_to_alt':
        opts['alt_space'], opts['alt_density'] = _check_altspec(alt_spec)
        if (opts['alt_space'] == 'MNI152'
                and (src_space != 'MNI152' or trg_space != 'MNI152')):
            raise ValueError('Cannot transform to "MNI152" system if either '
                             '`src` or `trg` are not in "MNI152" system.')
    elif (resampling == 'transform_to_src' and src_space == 'MNI152'
            and trg_space != 'MNI152'):
        err = ('Specified `src_space` cannot be "MNI152" when `resampling` is '
               '"transform_to_src"')
    elif (resampling == 'transform_to_trg' and src_space != 'MNI152'
            and trg_space == 'MNI152'):
        err = ('Specified `trg_space` cannot be "MNI152" when `resampling` is '
               '"transform_to_trg"')
    elif (resampling == 'transform_to_alt' and opts['alt_space'] == 'MNI152'
            and (src_space != 'MNI152' or trg_space != 'MNI152')):
        err = ('Specified `alt_space` cannot be "MNI152" when `resampling` is '
               '"transform_to_alt"')
    if err is not None:
        raise ValueError(err)

    # MNI152 volumes are projected with mni_transform
    if ((src_space == "MNI152" or trg_space == "MNI152")
            and resampling == 'transform_to_alt'):
        func = mni_transform if src_space == 'MNI152' else transform_to_trg
        src = func(src, opts['alt_density'], src_space, opts['alt_space'],
                   method=method, hemi=hemi)[0]
        func = mni_transform if trg_space == 'MNI152' else transform_to_trg
        trg = func(trg, opts['alt_density'], trg_space, opts['alt_space'],
                   method=method, hemi=hemi)[0]
    elif src_space == 'MNI152' and trg_space != 'MNI152':
        src, trg = mni_transform(src, trg, src_space, trg_space,
                                 method=method, hemi=hemi)
    elif trg_space == 'MNI152' and src_space != 'MNI152':
        trg, src = mni_transform(trg, src, trg_space, src_space,
                                 method=method, hemi=hemi)
    elif src_space == 'MNI152' and src_space == 'MNI152':
        src, trg = load_nifti(src), load_nifti(trg)
        srcres = np.prod(nib.affines.voxel_sizes(src.affine))
        trgres = np.prod(nib.affines.voxel_sizes(trg.affine))
        if ((resampling == 'downsample_only' and srcres > trgres)
                or resampling == 'transform_to_src'):
            trg, src = mni_transform(trg, src, trg_space, src_space,
                                     method=method)
        elif ((resampling == 'downsample_only' and srcres <= trgres)
                or resampling == 'transform_to_trg'):
            src, trg = mni_transform(src, trg, src_space, trg_space,
                                     method=method)
    else:
        func = globals()[resampling]
        src, trg = func(src, trg, src_space, trg_space, hemi=hemi,
                        method=method, **opts)
        src, _ = zip(*transforms._check_hemi(src, hemi))
        trg, _ = zip(*transforms._check_hemi(trg, hemi))
        src = tuple(load_gifti(s) for s in src)
        trg = tuple(load_gifti(t) for t in trg)

    return src, trg


resample_images.__doc__ = """\
Resample `src` and `trg` to a common space and density.

The `resampling` strategy chooses the target:

1. ``'downsample_only'``: the lower density of the two (see
   :func:`downsample_only`); for two MNI152 volumes, the coarser voxel
   size.
2. ``'transform_to_src'``: the space and density of `src`.
3. ``'transform_to_trg'``: the space and density of `trg`.
4. ``'transform_to_alt'``: the space and density of `alt_spec`.

An MNI152 map with a surface map is projected to the surface space.

Parameters
----------
{resample_in}
{hemi}
resampling
    Strategy, one of the four above.
alt_spec
    ``(space, density)`` target of ``'transform_to_alt'``.

Returns
-------
src, trg
    The resampled maps: tuples of ``nib.GiftiImage`` for surface data,
    ``nib.Nifti1Image`` for two MNI152 volumes.

Raises
------
ValueError
    If `resampling` is not valid, if `alt_spec` is not a valid
    ``(space, density)`` pair, or if the strategy would resample a surface
    map into MNI152.
""".format(**_resampling_docs)

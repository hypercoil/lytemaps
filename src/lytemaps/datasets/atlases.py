# -*- coding: utf-8 -*-
"""Fetchers for the neuromaps template atlases, downloaded if missing."""

import os
from collections import namedtuple
from pathlib import Path
from typing import Any, Mapping, Sequence

from pooch import Untar

from .utils import (
    ATLASES,
    Bunch,
    get_data_dir,
)

SURFACE = namedtuple('Surface', ('L', 'R'))
"""Named tuple of the left and right hemisphere files of a surface."""
ALIAS = dict(
    fslr='fsLR', fsavg='fsaverage', mni152='MNI152', mni='MNI152',
    FSLR='fsLR', CIVET='civet'
)
"""Canonical atlas name of each alias."""
DENSITIES = dict(
    civet=['41k', '164k'],
    fsaverage=['3k', '10k', '41k', '164k'],
    fsLR=['4k', '8k', '32k', '164k'],
    MNI152=['1mm', '2mm', '3mm'],
)
"""Available densities, or resolutions for MNI152, of each atlas."""


_atlas_docs = dict(
    verbose="""\
verbose
    Verbosity of the download. Currently unused.\
""",
    genericatlas="""\
Bunch
    Paths to the atlas files, by file type.\
""",
    surfatlas="""\
Bunch
    ``(L, R)`` named tuples of paths to the atlas files, by surface type
    (and ``medial``, ``sulc`` and ``vaavg`` for the medial-wall labels,
    sulcal depth and average vertex area).\
"""
)


def _sanitize_atlas(atlas: str) -> str:
    """Resolve aliases of `atlas` and check that it is valid.
    """
    atlas = ALIAS.get(atlas, atlas)
    if atlas not in DENSITIES:
        raise ValueError(f'Invalid atlas: {atlas}.')
    return atlas


def _bunch_outputs(keys: Any, values: Any, surface: bool = True) -> Bunch:
    """Pair `values` by hemisphere if `surface`, and zip them with `keys`.
    """
    if surface:
        values = [SURFACE(*values[i:i + 2]) for i in range(0, len(values), 2)]
    return Bunch(**dict(zip(keys, values)))


def _fetch_atlas(
    atlas: str,
    density: str,
    keys: Sequence[Any],
    verbose: int = 1,
) -> Bunch:
    """Fetch the files of `atlas`.
    """

    atlas = _sanitize_atlas(atlas)
    densities = DENSITIES[atlas]
    if density not in densities:
        raise ValueError(f'Invalid density: {density}. Must be one of '
                         f'{densities}')

    resource_name = f'tpl-{atlas}_granularity-{density}.tar.gz'
    ATLASES.fetch(
        resource_name, processor=Untar(extract_dir='.')
    )

    if atlas == 'MNI152':
        filenames = [
            f'tpl-MNI152NLin2009cAsym_res-{density}{suff}.nii.gz'
            for suff in ('_T1w', '_T2w', '_PD', '_desc-brain_mask',
                         '_label-csf_probseg', '_label-gm_probseg',
                         '_label-wm_probseg')
        ]
        if density in ('1mm', '2mm'):
            filenames += [
                f'tpl-MNI152NLin6Asym_res-{density}{suff}.nii.gz'
                for suff in ('_T1w', '_desc-brain_mask')
            ]

    else:
        filenames = [
            'tpl-{}_den-{}_hemi-{}_{}.surf.gii'
            .format(atlas, density, hemi, surf)
            for surf in keys
            for hemi in ('L', 'R')
        ] + [
            'tpl-{}_den-{}_hemi-{}_desc-{}.gii'
            .format(atlas, density, hemi, desc)
            for desc in ('nomedialwall_dparc.label',
                         'sulc_midthickness.shape',
                         'vaavg_midthickness.shape')
            for hemi in ('L', 'R')
        ]
        keys += ['medial', 'sulc', 'vaavg']

    filenames = [os.path.join('atlases', atlas, fn) for fn in filenames]
    data = [Path(get_data_dir()) / fn for fn in filenames]

    return _bunch_outputs(keys, data, atlas != 'MNI152')


def fetch_civet(density: str = '41k', verbose: int = 1) -> Bunch:
    keys = ['white', 'midthickness', 'inflated', 'veryinflated', 'sphere']
    return _fetch_atlas(
        'civet', density, keys, verbose=verbose
    )


fetch_civet.__doc__ = """
Fetch the CIVET surface atlas, downloading it if missing.

Parameters
----------
density
    Vertex density, one of {{'{densities}'}}.
{verbose}

Returns
-------
{surfatlas}
""".format(**_atlas_docs, densities="', '".join(DENSITIES['civet']))


def fetch_fsaverage(density: str = '41k', verbose: int = 1) -> Bunch:
    keys = ['white', 'pial', 'inflated', 'sphere']
    return _fetch_atlas(
        'fsaverage', density, keys, verbose=verbose
    )


fetch_fsaverage.__doc__ = """
Fetch the fsaverage surface atlas, downloading it if missing.

Parameters
----------
density
    Vertex density, one of {{'{densities}'}}.
{verbose}

Returns
-------
{surfatlas}
""".format(**_atlas_docs, densities="', '".join(DENSITIES['fsaverage']))


def fetch_fslr(density: str = '32k', verbose: int = 1):
    keys = ['midthickness', 'inflated', 'veryinflated', 'sphere']
    if density in ('4k', '8k'):
        keys.remove('veryinflated')
    return _fetch_atlas(
        'fsLR', density, keys, verbose=verbose
    )


fetch_fslr.__doc__ = """
Fetch the fsLR surface atlas, downloading it if missing.

Parameters
----------
density
    Vertex density, one of {{'{densities}'}}.
{verbose}

Returns
-------
{surfatlas}
""".format(**_atlas_docs, densities="', '".join(DENSITIES['fsLR']))


def fetch_mni152(density: str = '1mm', verbose: int = 1) -> Bunch:
    keys = ['2009cAsym_T1w', '2009cAsym_T2w', '2009cAsym_PD',
            '2009cAsym_brainmask', '2009cAsym_CSF', '2009cAsym_GM',
            '2009cAsym_WM']
    if density in ('1mm', '2mm'):
        keys += ['6Asym_T1w', '6Asym_brainmask']
    return _fetch_atlas(
        'MNI152', density, keys, verbose=verbose
    )


fetch_mni152.__doc__ = """
Fetch the MNI152 volume atlas, downloading it if missing.

The atlas holds the MNI152NLin2009cAsym T1w, T2w and PD images, brain
mask and tissue probability maps, and at 1 mm and 2 mm the
MNI152NLin6Asym T1w image and brain mask.

Parameters
----------
density
    Resolution, one of {{'{densities}'}}.
{verbose}

Returns
-------
{genericatlas}
""".format(**_atlas_docs, densities="', '".join(DENSITIES['MNI152']))


def fetch_regfusion(atlas: str, verbose: int = 1) -> Bunch:
    atlas = _sanitize_atlas(atlas)
    densities = DENSITIES[atlas].copy()
    invalid = dict(civet=('164k',), fsLR=('4k', '8k'))
    for remove in invalid.get(atlas, []):
        densities.remove(remove)

    ATLASES.fetch(
        'regfusion.tar.gz', processor=Untar(extract_dir='.')
    )

    filenames = [
        'tpl-MNI152_space-{}_den-{}_hemi-{}_regfusion.txt'
        .format(atlas, density, hemi)
        for density in densities
        for hemi in ['L', 'R']
    ]
    filenames = [os.path.join('atlases', 'regfusion', fn) for fn in filenames]
    data = [Path(get_data_dir()) / fn for fn in filenames]
    return _bunch_outputs(densities, data)


fetch_regfusion.__doc__ = """
Fetch the registration-fusion files that map MNI152 to the surface `atlas`.

Parameters
----------
atlas
    Surface atlas, one of ``'civet'``, ``'fsaverage'`` and ``'fsLR'``, or
    an alias.
{verbose}

Returns
-------
Bunch
    ``(L, R)`` named tuples of paths to the registration-fusion files, by
    density. CIVET 164k and fsLR 4k and 8k are not available.

Raises
------
ValueError
    If `atlas` is not a valid atlas.
""".format(**_atlas_docs)


def fetch_atlas(atlas: str, density: str, verbose: int = 1) -> Bunch:
    atlas = _sanitize_atlas(atlas)
    fetcher = globals()[f'fetch_{atlas.lower()}']
    return fetcher(density, verbose=verbose)


fetch_atlas.__doc__ = """
Fetch the template atlas `atlas` at `density`.

Parameters
----------
atlas
    Atlas, one of {{'{atlases}'}}, or an alias.
density
    Density or resolution, one of those of `atlas` in :data:`DENSITIES`.
{verbose}

Returns
-------
Bunch
    The return of the fetcher of `atlas`, such as :func:`fetch_fslr`.

Raises
------
ValueError
    If `atlas` or `density` is not valid.
""".format(**_atlas_docs, atlases="', '".join(DENSITIES.keys()))


def fetch_all_atlases(verbose: int = 1) -> Mapping[str, Mapping[str, Bunch]]:
    atlases = {'regfusion': {}}
    for key, resolutions in DENSITIES.items():
        atlases[key] = {}
        for res in resolutions:
            atlases[key][res] = \
                fetch_atlas(key, res, verbose=verbose)
        if key != 'MNI152':
            atlases['regfusion'][key] = \
                fetch_regfusion(key, verbose=verbose)

    return atlases


fetch_all_atlases.__doc__ = """
Fetch every template atlas at every density, and registration fusion.

Parameters
----------
verbose
    Verbosity of the download. Currently unused.

Returns
-------
dict
    Atlases by name and density, and under ``'regfusion'`` the
    registration-fusion files by surface atlas.
"""


def get_atlas_dir(atlas: str) -> Path:
    try:
        atlas = _sanitize_atlas(atlas)
    except ValueError as err:
        if atlas != 'regfusion':
            raise err
    return Path(get_data_dir()) / 'atlases' / atlas


get_atlas_dir.__doc__ = """
Return the directory of `atlas` in the data directory.

Parameters
----------
atlas
    Atlas name or alias, or ``'regfusion'``.

Returns
-------
pathlib.Path
    Path to the directory; it might not exist yet.

Raises
------
ValueError
    If `atlas` is not a valid atlas.
""".format(**_atlas_docs)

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
    # BME-X templates are a single 0.8mm-iso template family (8
    # age cohorts x {T1w, T2w}, cohort-1 fetal is T2w-only). The
    # 'all' key reflects the single tarball that packages every
    # cohort + modality; per-cohort + per-modality selection
    # happens inside ``fetch_bmex``.
    BMEX=['all'],
)
"""Available densities, or resolutions for MNI152, of each atlas."""

# Cohort label aliases for BME-X (cohorts 1..8 = fetal, then
# 0/3/6/9/12/18/24-month). The canonical id is the integer; the
# string labels are convenience for callers who'd rather write
# ``fetch_bmex(cohort='month24')`` than ``cohort=8``.
_BMEX_COHORT_ALIAS: Mapping[Any, int] = {
    'fetal': 1, 1: 1, '1': 1,
    'month0': 2, 'mo0': 2, '0mo': 2, 2: 2, '2': 2,
    'month3': 3, 'mo3': 3, '3mo': 3, 3: 3, '3': 3,
    'month6': 4, 'mo6': 4, '6mo': 4, 4: 4, '4': 4,
    'month9': 5, 'mo9': 5, '9mo': 5, 5: 5, '5': 5,
    'month12': 6, 'mo12': 6, '12mo': 6, 6: 6, '6': 6,
    'month18': 7, 'mo18': 7, '18mo': 7, 7: 7, '7': 7,
    'month24': 8, 'mo24': 8, '24mo': 8, 8: 8, '8': 8,
    'adult': 8,  # Sun et al. NBME 2025: month24 is the adult-applicable variant
}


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


def fetch_bmex(
    cohort: Any = 'month24',
    suffix: str | None = None,
    verbose: int = 1,
) -> Bunch | Path:
    """Fetch BME-X (Brain MRI Enhancement) lifespan templates.

    The BME-X release ships **custom DBC-Lab averaged templates**
    at 0.8 mm isotropic spacing across 8 age cohorts -- fetal
    (T2w only) and the seven monthly ages 0/3/6/9/12/18/24 months
    (each with T1w and T2w). Per Sun et al. NBME 2025, the
    24-month cohort is also used for adult inference; we map
    ``cohort='adult'`` to cohort 8 for convenience.

    The templates are NOT derived from MNI152, MNI-Pediatric-Asym,
    MNI-Infant (Fonov), NIHPD, or the UNC Infant Atlas (Shi); they
    are custom averages co-registered to a shared internal frame
    (origin -73.3, -122.2, -137.3 mm; intensity range [0, 1000]).

    Parameters
    ----------
    cohort : int, str, or None, default 'month24'
        Cohort selector. Accepts the integer index 1-8, the
        string labels 'fetal', 'month0', 'month3', 'month6',
        'month9', 'month12', 'month18', 'month24', and the
        alias 'adult' for cohort 8. Pass None to get a Bunch
        of all 15 files (cohort 1 only has T2w; cohorts 2-8
        have both T1w and T2w).
    suffix : {'T1w', 'T2w'}, optional
        Modality. If given, returns a single Path. If None,
        returns a Bunch with the cohort's available modalities.
        Required-but-unavailable combinations (cohort=1 with
        suffix='T1w') raise ValueError.
    verbose : int

    Returns
    -------
    Path or Bunch
        Single Path if ``suffix`` is given; a Bunch keyed by
        ``T1w``/``T2w`` if ``suffix`` is None and ``cohort`` is
        specified; a Bunch keyed by ``cohort-N_suffix`` if both
        ``cohort`` and ``suffix`` are None.

    References
    ----------
    Sun Y., Wang L., et al. (2025). A foundation model for
    enhancing magnetic resonance images and downstream
    segmentation, registration and diagnostic tasks.
    Nature Biomedical Engineering. doi:10.1038/s41551-024-01283-7.
    """
    # Available (cohort, modalities) pairs. Cohort 1 (fetal) is T2-only.
    cohort_modalities = {
        i: (['T2w'] if i == 1 else ['T1w', 'T2w']) for i in range(1, 9)
    }

    def _fetch_one(ci: int, s: str) -> Path:
        """Pooch-fetch a single tpl-BMEX file by cohort + suffix."""
        registry_key = f'tpl-BMEX/tpl-BMEX_cohort-{ci}_res-08_{s}.nii.gz'
        return Path(ATLASES.fetch(registry_key))

    if cohort is None and suffix is None:
        # Bunch of all 15 files keyed by ``cohort_<N>_<suffix>``.
        flat: dict[str, Path] = {}
        for ci, mods in cohort_modalities.items():
            for s in mods:
                flat[f'cohort_{ci}_{s}'] = _fetch_one(ci, s)
        return _bunch_outputs(list(flat.keys()), list(flat.values()), False)

    if cohort is None:
        raise ValueError(
            'fetch_bmex: must specify cohort when suffix is given'
        )

    if cohort not in _BMEX_COHORT_ALIAS:
        raise ValueError(
            f'fetch_bmex: unknown cohort {cohort!r}; available: '
            f'{sorted({k for k in _BMEX_COHORT_ALIAS if isinstance(k, str)})}'
        )
    ci = _BMEX_COHORT_ALIAS[cohort]
    available = cohort_modalities[ci]

    if suffix is None:
        # Bunch with whatever modalities this cohort has.
        paths = [_fetch_one(ci, s) for s in available]
        return _bunch_outputs(available, paths, False)

    if suffix not in available:
        raise ValueError(
            f'fetch_bmex: cohort {cohort!r} (index {ci}) has no '
            f'{suffix} variant; available: {available}'
        )
    return _fetch_one(ci, suffix)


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

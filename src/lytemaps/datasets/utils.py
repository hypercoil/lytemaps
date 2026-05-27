# -*- coding: utf-8 -*-
"""Helpers for locating and downloading datasets."""

import hashlib
import json
import os
import warnings
from importlib.resources import files
from pathlib import Path
from typing import Any, List, Mapping, Optional, Tuple, Union

import pooch
import requests

RESTRICTED = ["grh4d"]
"""OSF projects whose files require an OSF token."""
BASE_URL = 'https://files.osf.io/v1/resources/'
"""Base URL of the OSF storage API.

Unused by :data:`ATLASES` and :data:`ANNOTATIONS`, whose registries give
the URL of every file.
"""


def _osfify_urls(data: Any, return_restricted: bool = True) -> Any:
    """Expand the ``url`` entries of `data` into OSF API URLs, recursively.

    A ``url`` given as ``[project, path]`` becomes an OSF storage URL. An
    entry whose ``url`` is None is dropped, as is a restricted entry unless
    `return_restricted`.

    Parameters
    ----------
    data
        Nested dicts and lists of dataset records.
    return_restricted
        If True, keep restricted entries, which require an OSF token.

    Returns
    -------
    Any
        `data`, with the URLs expanded.
    """

    OSF_API = "https://files.osf.io/v1/resources/{}/providers/osfstorage/{}"

    if isinstance(data, str) or data is None:
        return data
    elif 'url' in data:
        # if url is None then we this is a malformed entry and we should ignore
        if data['url'] is None:
            return
        # if the url isn't a string assume we're supposed to format it
        elif not isinstance(data['url'], str):
            if data['url'][0] in RESTRICTED and not return_restricted:
                return
            data['url'] = OSF_API.format(*data['url'])

    try:
        for key, value in data.items():
            data[key] = _osfify_urls(value, return_restricted)
    except AttributeError:
        for n, value in enumerate(data):
            data[n] = _osfify_urls(value, return_restricted)
        # drop the invalid entries
        data = [d for d in data if d is not None]

    return data


def _disaggregate_resources(return_restricted: bool = False) -> Tuple[
    Mapping[str, str],
    Mapping[str, str],
    Mapping[str, str],
    Mapping[str, str],
    Mapping[str, str],
]:
    fn = str(files('lytemaps').joinpath('datasets/data/osf.json'))
    with open(fn) as src:
        atlas_resources = _osfify_urls(json.load(src), return_restricted)

    annotations_resources = atlas_resources.pop('annotations')
    annotations_fnames = {
        (
            e.get('source'),
            e.get('desc'),
            e.get('space'),
            e.get('den'),
            e.get('res'),
            e.get('hemi'),
        ): str(Path(e['rel_path']) / e['fname'])
        for e in annotations_resources
    }
    annotations_registry = {
        fname: f"md5:{e['checksum']}"
        for (fname, e) in zip(
            annotations_fnames.values(),
            annotations_resources,
        )
    }
    annotations_urls = {
        fname: e['url']
        for (fname, e) in zip(
            annotations_fnames.values(),
            annotations_resources,
        )
    }

    atlas_registry = {}
    atlas_urls = {}

    for atlas, data in atlas_resources.items():
        try:
            for granularity, info in data.items():
                # Detect the per-file lazy-fetch model: granularities
                # that are already BIDS-style filename stems (contain
                # any of ``cohort-``, ``res-``, ``hemi-``, or a
                # literal ``.json``/``.tsv``/``.gii``/``.nii``
                # extension) name a single file rather than a per-
                # density tarball. Register them with their real
                # filenames so pooch caches/saves them correctly.
                # Falls back to the tarball naming for the legacy
                # density-keyed entries (civet, fsaverage, fsLR,
                # MNI152).
                is_per_file = (
                    any(tok in granularity for tok in ('cohort-', 'res-', 'hemi-'))
                    or granularity.endswith(('.json', '.tsv', '.gii', '.gii.gz', '.nii', '.nii.gz'))
                )
                if is_per_file:
                    if any(granularity.endswith(ext) for ext in ('.json', '.tsv', '.gii', '.gii.gz', '.nii', '.nii.gz')):
                        # Already has an extension; register as-is
                        # under the atlas's tpl-<atlas>/ subdir.
                        fname = granularity
                    else:
                        # Entity stem; default to .nii.gz (the BME-X
                        # convention; revisit if a per-file atlas
                        # ships .gii or other extensions).
                        fname = f'tpl-{atlas}_{granularity}.nii.gz'
                    key = f'tpl-{atlas}/{fname}'
                else:
                    key = f'tpl-{atlas}_granularity-{granularity}.tar.gz'
                url = info['url']
                md5 = f"md5:{info['md5']}"
                atlas_registry[key] = md5
                atlas_urls[key] = url
        except (AttributeError, TypeError):
            key = f'{atlas}.tar.gz'
            url = data['url']
            md5 = f"md5:{data['md5']}"
            atlas_registry[key] = md5
            atlas_urls[key] = url

    return (
        atlas_registry,
        atlas_urls,
        annotations_registry,
        annotations_urls,
        annotations_fnames,
    )

(
    _ATLAS_REGISTRY,
    _ATLAS_URLS,
    _ANNOTATIONS_REGISTRY,
    _ANNOTATIONS_URLS,
    ANNOTATIONS_FNAMES,
) = _disaggregate_resources()

ATLASES = pooch.create(
    path=pooch.os_cache('neuromaps'),
    base_url=BASE_URL,
    # TODO: Set version number -- i.e,
    # version='0.1.0',
    # This will also require forgoing the custom URL scheme above.
    # See https://www.fatiando.org/pooch/latest/multiple-urls.html
    # for more details.
    registry=_ATLAS_REGISTRY,
    urls=_ATLAS_URLS,
    env='NEUROMAPS_DATA',
)
"""pooch registry of the template atlases.

The files are cached in ``neuromaps`` in the user cache directory, or in
``$NEUROMAPS_DATA``.
"""
ANNOTATIONS = pooch.create(
    path=pooch.os_cache('neuromaps/annotations'),
    base_url=BASE_URL,
    # TODO: Set version number -- i.e,
    # version='0.1.0',
    # This will also require forgoing the custom URL scheme above.
    # See https://www.fatiando.org/pooch/latest/multiple-urls.html
    # for more details.
    registry=_ANNOTATIONS_REGISTRY,
    urls=_ANNOTATIONS_URLS,
    env='NEUROMAPS_DATA',
)
"""pooch registry of the brain annotations.

The files are cached in ``neuromaps/annotations`` in the user cache
directory, or in ``$NEUROMAPS_DATA``.
"""


def get_dataset_info(
    name: str,
    return_restricted: bool = True,
) -> Union[Mapping, List[Mapping]]:
    """Return the records of the dataset `name` in the dataset index.

    Parameters
    ----------
    name
        Dataset name, a top-level key of the index (``'annotations'``, or an
        atlas name).
    return_restricted
        If True, include restricted entries, which require an OSF token.

    Returns
    -------
    dict or list of dict
        The records of `name`, with OSF URLs expanded.

    Raises
    ------
    KeyError
        If `name` is not in the index.
    """

    fn = str(files('lytemaps').joinpath('datasets/data/osf.json'))
    with open(fn) as src:
        osf_resources = _osfify_urls(json.load(src), return_restricted)

    try:
        resource = osf_resources[name]
    except KeyError:
        raise KeyError("Provided dataset '{}' is not valid. Must be one of: {}"
                       .format(name, sorted(osf_resources.keys())))

    return resource


def get_data_dir(data_dir: Optional[str] = None) -> str:
    """Return the neuromaps data directory, creating it if needed.

    Parameters
    ----------
    data_dir
        Data directory. If None, ``$NEUROMAPS_DATA``, or the ``neuromaps``
        directory of the user cache (:func:`pooch.os_cache`) if that is unset.

    Returns
    -------
    str
        Path to the data directory, with ``~`` expanded.
    """

    if data_dir is None:
        data_dir = os.environ.get(
            'NEUROMAPS_DATA',
            pooch.os_cache('neuromaps'),
        )
    data_dir = os.path.expanduser(data_dir)
    if not os.path.exists(data_dir):
        os.makedirs(data_dir)

    return data_dir


def _get_token(token: Optional[str] = None) -> Optional[str]:
    """Return `token`, or ``$NEUROMAPS_OSF_TOKEN`` if `token` is None."""

    if token is None:
        token = os.environ.get('NEUROMAPS_OSF_TOKEN', None)

    return token


def _get_session(token: Optional[str] = None) -> requests.Session:
    """Return a ``requests.Session`` authorised by the OSF token `token`.

    Without a token (see :func:`_get_token`), the session sends no
    authorisation header.
    """

    session = requests.Session()
    token = _get_token(token)
    if token is not None:
        session.headers['Authorization'] = 'Bearer {}'.format(token)

    return session


def _md5_sum_file(path: str) -> str:
    """Return the MD5 hex digest of the file at `path`."""
    # from nilearn
    with open(path, 'rb') as f:
        m = hashlib.md5()
        while True:
            data = f.read(8192)
            if not data:
                break
            m.update(data)
    return m.hexdigest()


class Bunch(dict):
    """Dictionary whose keys are also attributes."""

    def __init__(self, **kwargs):
        super().__init__(kwargs)

        # Map from deprecated key to warning message
        self.__dict__["_deprecated_key_to_warnings"] = {}

    def __getitem__(self, key):
        if key in self.__dict__.get("_deprecated_key_to_warnings", {}):
            warnings.warn(
                self._deprecated_key_to_warnings[key],
                FutureWarning,
            )
        return super().__getitem__(key)

    def _set_deprecated(
        self,
        value,
        *,
        new_key,
        deprecated_key,
        warning_message,
    ):
        """Set key in dictionary to be deprecated with its warning message."""
        self.__dict__[
            "_deprecated_key_to_warnings"
        ][deprecated_key] = warning_message
        self[new_key] = self[deprecated_key] = value

    def __setattr__(self, key, value):
        self[key] = value

    def __dir__(self):
        return self.keys()

    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError:
            raise AttributeError(key)

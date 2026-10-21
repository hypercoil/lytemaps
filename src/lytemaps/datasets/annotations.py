# -*- coding: utf-8 -*-
"""Fetchers for brain annotations, downloaded if missing."""

import re
import warnings
from collections import defaultdict
from typing import List, Mapping, Optional, Sequence, Tuple, Union

import numpy as np

from .utils import (
    ANNOTATIONS,
    ANNOTATIONS_FNAMES,
    get_dataset_info,
)

MATCH = re.compile(
    r'source-(\S+)_desc-(\S+)_space-(\S+)_(?:den|res)-(\d+[k|m]{1,2})_'
)


def _groupby_match(
    fnames: Sequence[str],
    return_single: bool = False,
) -> Mapping[Tuple[str, str, str, str], Union[str, List[str]]]:
    """Group the files in `fnames` by (source, desc, space, den or res).

    Parameters
    ----------
    fnames
        Filenames to group.
    return_single
        If True and there is only one group, return the value of that group
        instead of the dict.

    Returns
    -------
    dict
        Maps each (source, desc, space, den or res) tuple to a filename, or to
        a list of filenames if there are several.
    """

    out = defaultdict(list)
    for fn in fnames:
        out[MATCH.search(fn).groups()].append(fn)

    out = {k: v if len(v) > 1 else v[0] for k, v in out.items()}

    if return_single and len(out) == 1:
        out = list(out.values())[0]

    return out


def _match_annot(info: Mapping, **kwargs) -> List[Mapping]:
    """Select the annotations of `info` that match `kwargs`.

    Parameters
    ----------
    info
        Annotation records.
    **kwargs
        Values to match, by key (``source``, ``desc``, ``space``, ``den``,
        ``res``, ``hemi``, ``tags``, ``format``). A string matches equal
        values, and ``'all'`` any value; a list matches any value in the
        list, or for ``tags`` every value. ``den`` and ``res`` are matched
        together: a record matches if the record's ``den`` or ``res`` is
        among the values given for either.

    Returns
    -------
    list of dict
        The matching records.
    """

    # tags should always be a list
    tags = kwargs.get('tags')
    if tags is not None and isinstance(tags, str):
        kwargs['tags'] = [tags]

    # 'den' and 'res' are a special case because these are mutually exclusive
    # values (only one will ever be set for a given annotation) so we want to
    # match on _either_, not both, if and only if both are provided as keys.
    # if only one is specified as a key then we should exclude the other!
    denres = []
    for vals in (kwargs.get('den'), kwargs.get('res')):
        vals = [vals] if isinstance(vals, str) else vals
        if vals is not None:
            denres.extend(vals)

    out = []
    for dset in info:
        match = True
        for key in ('source', 'desc', 'space', 'hemi', 'tags', 'format'):
            comp, value = dset.get(key), kwargs.get(key)
            if value is None:
                continue
            elif value is not None and comp is None:
                match = False
            elif isinstance(value, str):
                if value != 'all':
                    match = match and comp == value
            else:
                func = all if key == 'tags' else any
                match = match and func(f in comp for f in value)
        if len(denres) > 0:
            match = match and (dset.get('den') or dset.get('res')) in denres
        if match:
            out.append(dset)

    return out


def available_annotations(
    source: Optional[Union[str, Sequence[str]]] = None,
    desc: Optional[Union[str, Sequence[str]]] = None,
    space: Optional[Union[str, Sequence[str]]] = None,
    den: Optional[Union[str, Sequence[str]]] = None,
    res: Optional[Union[str, Sequence[str]]] = None,
    hemi: Optional[Union[str, Sequence[str]]] = None,
    tags: Optional[Union[str, Sequence[str]]] = None,
    format: Optional[Union[str, Sequence[str]]] = None,
    return_restricted: bool = False,
) -> List[str]:
    """List the annotations that :func:`fetch_annotation` can download.

    Parameters
    ----------
    source, desc, space, den, res, hemi, tags, format
        Values to match, as in :func:`fetch_annotation`.
    return_restricted
        If True, include restricted annotations, which require an OSF token.

    Returns
    -------
    list of tuple
        The matching annotations, as (source, desc, space, den or res)
        tuples.
    """

    info = _match_annot(get_dataset_info('annotations', return_restricted),
                        source=source, desc=desc, space=space, den=den,
                        res=res, hemi=hemi, tags=tags, format=format)
    fnames = [dset['fname'] for dset in info]

    return list(_groupby_match(fnames, return_single=False).keys())


def available_tags(return_restricted: bool = False) -> List[str]:
    """List the tags of the annotations, sorted.

    Parameters
    ----------
    return_restricted
        If True, include the tags of restricted annotations.

    Returns
    -------
    list of str
        The tags.
    """

    tags = set()
    for dset in get_dataset_info('annotations', return_restricted):
        if dset['tags'] is not None:
            tags.update(dset['tags'])
    return sorted(tags)


def fetch_annotation(
    *,
    source: Optional[Union[str, Sequence[str]]] = None,
    desc: Optional[Union[str, Sequence[str]]] = None,
    space: Optional[Union[str, Sequence[str]]] = None,
    den: Optional[Union[str, Sequence[str]]] = None,
    res: Optional[Union[str, Sequence[str]]] = None,
    hemi: Optional[Union[str, Sequence[str]]] = None,
    tags: Optional[Union[str, Sequence[str]]] = None,
    format: Optional[Union[str, Sequence[str]]] = None,
    return_single: bool = True,
    token: Optional[str] = None,
    verbose: int = 1,
) -> Mapping[Tuple[str, str, str, str], Union[str, List[str]]]:
    """Download the brain annotations that match the given values.

    Parameters
    ----------
    source, desc, space, den, res, hemi, tags, format
        Values to match. A string matches equal values, and ``'all'`` any
        value; a list matches any of its values, or for `tags` all of them. A
        parameter left as None places no constraint. `den` and `res` are
        matched together.
    return_single
        If True and only one annotation matches, return its file or files
        instead of the dict.
    token
        OSF personal access token. Currently unused: restricted annotations
        cannot be fetched.
    verbose
        Verbosity; above 1, the number of matching annotations is printed.

    Returns
    -------
    dict
        Maps each (source, desc, space, den or res) tuple to the path of the
        downloaded file, or to a list of paths for an annotation with one file
        per hemisphere.

    Raises
    ------
    ValueError
        If every matching parameter is None.

    Warns
    -----
    UserWarning
        If an MNI152 map of ``beliveau2017`` or ``norgaard2021`` matches;
        these are best used in fsaverage space, and the MNI152 maps for
        subcortical data only.
    """

    # check input parameters to ensure we're fetching _something_
    supplied = False
    for val in (source, desc, space, den, res, hemi, tags, format):
        if val is not None:
            supplied = True
            break
    if not supplied:
        raise ValueError('Must provide at least one parameters on which to '
                         'match annotations. If you want to fetch all '
                         'annotations set any of the parameters to "all".')

    # TODO: We've removed support for tokens in our "lytemaps" fork of
    #       neuromaps, but in principle it should be easy to add back in
    #       as a simple header argument to Pooch.fetch(). The logistically
    #       annoying part is creating a test dataset that requires a token to
    #       access.
    info = _match_annot(get_dataset_info('annotations'), #, return_restricted),
                        source=source, desc=desc, space=space, den=den,
                        res=res, hemi=hemi, tags=tags, format=format)
    if verbose > 1:
        print(f'Identified {len(info)} datasets matching specified parameters')

    data = []
    for dset in info:
        fname = ANNOTATIONS_FNAMES[(
            dset.get('source'),
            dset.get('desc'),
            dset.get('space'),
            dset.get('den'),
            dset.get('res'),
            dset.get('hemi'),
        )]
        fn = ANNOTATIONS.fetch(fname=str(fname))
        data.append(str(fn))

    # warning for specific maps
    warn = [np.logical_and(np.logical_or(dset['source'] == 'beliveau2017',
                                         dset['source'] == 'norgaard2021'),
                           dset['space'] == 'MNI152') for dset in info]
    if any(warn):
        warnings.warn('Data from beliveau2017 and norgaard2021 is best used in'
                      ' the provided fsaverage space '
                      '(e.g. source=\'beliveau2017\', space=\'fsaverage\', '
                      'den=\'164k\'). MNI152 maps should only be used for '
                      'subcortical data.')
    return _groupby_match(data, return_single=return_single)

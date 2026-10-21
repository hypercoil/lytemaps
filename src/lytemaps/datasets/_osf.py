# -*- coding: utf-8 -*-
"""Reading and writing of the ``data/osf.json`` dataset index."""

import json
import os
from importlib.resources import files

from .utils import _get_session, _md5_sum_file

# uniquely identify each item ('hemi' can be None)
FNAME_KEYS = ['source', 'desc', 'space', 'den', 'res', 'hemi']
# auto-generated (checksum can be None if file doest not exist)
AUTO_KEYS = ['format', 'fname', 'rel_path', 'checksum']
# required keys but values are all optional
COND_KEYS = ['title', 'tags', 'redir', 'url']
# minimal keys for each item
MINIMAL_KEYS = FNAME_KEYS + AUTO_KEYS + COND_KEYS
# keys for redirection
REDIR_KEYS = ['space', 'den']
# keys for more metadata (unique for each source)
INFO_KEYS = ['source', 'refs', 'comments', 'demographics']

# distribution JSON
OSFJSON = str(files('lytemaps').joinpath('datasets/data/osf.json'))


def parse_filename(fname, return_ext=True, verbose=False):
    """Parse the BIDS-like filename `fname` into a dictionary.

    The ``key-value`` pairs of the stem become the entries; a bare
    ``feature`` part is skipped.

    Parameters
    ----------
    fname
        Filename to parse.
    return_ext
        If True, also return the extension.
    verbose
        If True, print the parsed dictionary.

    Returns
    -------
    info
        The ``key-value`` pairs of `fname`, as a dict; None, after printing a
        message, if `fname` is not in the expected format.
    ext
        Extension of `fname`, without the leading dot; returned if
        `return_ext`.
    """

    try:
        base, *ext = fname.split('.')
        fname_dict = dict([
            pair.split('-') for pair in base.split('_') if pair != 'feature'
        ])
    except ValueError:
        print('Wrong filename format!')
        return

    if verbose:
        print(fname_dict)

    if return_ext:
        return fname_dict, '.'.join(ext)

    return fname_dict


def parse_fname_list(fname, verbose=False):
    """Read BIDS-like filenames from `fname` and parse each into keys.

    Parameters
    ----------
    fname
        Path to a text file with one filename per line.
    verbose
        If True, print the parsed dictionaries and the filenames.

    Returns
    -------
    list of dict
        The keys of each filename, as returned by :func:`parse_filename`.
    """

    with open(fname, 'r', encoding='utf-8') as src:
        fname_list = [name.strip() for name in src.readlines()]
    data = [
        parse_filename(name, return_ext=False, verbose=verbose)
        for name in fname_list
    ]
    if verbose:
        print(fname_list)

    return data


def parse_json(fname, root='annotations'):
    """Load the JSON file `fname` and return the value under `root`.

    Parameters
    ----------
    fname
        Path to the JSON file.
    root
        Key, or sequence of nested keys, of the value to return; an empty
        sequence returns the whole document.

    Returns
    -------
    Any
        The value under `root`.
    """

    if isinstance(root, str):
        root = [root]

    with open(fname, 'r', encoding='utf-8') as src:
        data = json.load(src)

    for key in root:
        data = data[key]

    return data


def write_json(data, fname, root='annotations', indent=4):
    """Save `data` under the key `root` of the JSON file `fname`.

    If `fname` exists, its other keys are kept and `data` is merged into its
    `root` entries: an entry with the same ``fname``, ``rel_path`` and
    ``checksum`` as an item of `data` is replaced by that item.

    Parameters
    ----------
    data
        List of annotation records.
    fname
        Path to the JSON file.
    root
        Key under which `data` is stored.
    indent
        Indentation of the JSON file.

    Returns
    -------
    str or os.PathLike
        `fname`.

    Raises
    ------
    ValueError
        If `root` is not a str.
    """

    if not isinstance(root, str):
        raise ValueError(f'Provided `root` must be a str. Received: {root}')

    # if `fname` already exists we want to update it, not overwrite it!
    output = {root: []}
    if os.path.isfile(fname) and os.stat(fname).st_size != 0:
        output = parse_json(fname, [])
    if output.get(root) is None:
        output[root] = []

    # update entries in output json if they already exist; otherwise, overwrite
    keys = ('fname', 'rel_path', 'checksum')
    missing = []
    for n, entry in enumerate(output[root]):
        comp = {k: entry[k] for k in keys}
        match = False
        for item in data:
            red = {k: item[k] for k in keys}
            if comp == red:
                output[root][n] = item
                match = True
        if not match:
            missing.append(item)

    output[root].extend(missing)

    # save to disk
    with open(fname, 'w', encoding='utf-8') as dest:
        json.dump(output, dest, indent=indent)

    return fname


def complete_json(input_data, ref_keys='minimal', input_root=None,
                  output_fname=None, output_root=None):
    """Fill each annotation record with the reference keys, ``None`` if absent.

    Parameters
    ----------
    input_data
        Records, as a list of dicts or a path to a JSON file.
    ref_keys
        ``'minimal'`` for :data:`MINIMAL_KEYS`, ``'info'`` for
        :data:`INFO_KEYS`.
    input_root
        Key of the records in the JSON file `input_data`; by default
        ``'annotations'`` for ``'minimal'`` and ``'info'`` for ``'info'``.
    output_fname
        If given, the completed records are also written to this JSON file
        with :func:`write_json`.
    output_root
        Key of the records in `output_fname`; `input_root` if None.

    Returns
    -------
    list of dict
        The completed records, with exactly the reference keys.

    Raises
    ------
    ValueError
        If `ref_keys` is not ``'minimal'`` or ``'info'``.
    """
    valid_keys = ['minimal', 'info']
    if ref_keys not in valid_keys:
        raise ValueError(f'Invalid ref_keys: {ref_keys}. Must be one of '
                         f'{valid_keys}')

    # this is to add missing fields to existing data
    # could accept data dict list or filename as input
    # set minimal vs info
    if ref_keys == 'minimal':
        ref_keys = MINIMAL_KEYS
        if input_root is None:
            input_root = 'annotations'
    elif ref_keys == 'info':
        ref_keys = INFO_KEYS
        if input_root is None:
            input_root = 'info'

    # check input
    if not isinstance(input_data, list):
        input_data = parse_json(input_data, root=input_root)

    # make output
    output = []
    for item in input_data:
        output.append({
            key: (item[key] if key in item else None)
            for key in ref_keys
        })

    # write output
    if output_fname is not None:
        if output_root is None:
            output_root = input_root
        write_json(output, output_fname, root=output_root)

    return output


def check_missing_keys(fname, root='annotations'):
    """Check that every record in `fname` has the keys of :data:`MINIMAL_KEYS`.

    Parameters
    ----------
    fname
        Path to a JSON file of records, or a single record as a dict.
    root
        Key, or nested keys, of the records in the JSON file.

    Returns
    -------
    list of list of str
        The missing keys of each record; every list is empty.

    Raises
    ------
    KeyError
        If any record lacks a key; fill them with :func:`complete_json`.
    """

    try:
        data = parse_json(fname, root=root)
    except TypeError:
        if isinstance(fname, dict):
            data = [fname]

    is_missing_keys, info = False, []
    for item in data:
        missing = sorted(set(MINIMAL_KEYS) - set(item))
        if len(missing) > 0:
            is_missing_keys = True
        info.append(missing)

    if is_missing_keys:
        raise KeyError('Data in provided `fname` are missing some keys. '
                       'Please use `lytemaps.datasets._osf.complete_json`'
                       ' to fill missing keys')

    return info


def generate_auto_keys(item):
    """Return a copy of `item` with the keys of :data:`AUTO_KEYS` generated.

    ``format`` is ``'surface'`` if `item` has ``den`` or ``hemi``, or
    ``'volume'`` if it has ``res``; ``fname`` and ``rel_path`` follow from the
    other keys, and a missing ``checksum`` is set to the MD5 sum of the file,
    if the file exists relative to the current directory.

    Parameters
    ----------
    item
        Annotation record.

    Returns
    -------
    dict
        The completed record.

    Raises
    ------
    ValueError
        If the format cannot be determined.
    """

    item = item.copy()

    pref = 'source-{source}_desc-{desc}_space-{space}'
    surffmt = pref + '_den-{den}_hemi-{hemi}_feature.func.gii'
    volfmt = pref + '_res-{res}_feature.nii.gz'

    # check format by checking 'hemi'
    is_surface = ('den' in item or 'hemi' in item
                  or item.get('format') == 'surface')
    is_volume = 'res' in item or item.get('format') == 'volume'

    if is_surface:  # this is surface file
        item['format'] = 'surface'
        item['fname'] = surffmt.format(**item)
    elif is_volume:  # this is volume file
        item['format'] = 'volume'
        item['fname'] = volfmt.format(**item)
    else:
        raise ValueError('Missing keys to determine surface/volumetric format '
                         'of data')

    item['rel_path'] = os.path.join(*[
        item[key] for key in ['source', 'desc', 'space']
    ])

    # check file existence
    filepath = os.path.join(item['rel_path'], item['fname'])
    if item['fname'] is not None and os.path.isfile(filepath):
        if item.get('checksum') is None:
            item['checksum'] = _md5_sum_file(filepath)

    return item


def clean_minimal_keys(item):
    """Remove the keys incompatible with ``item['format']``, in place.

    A surface record loses ``res``; a volume record loses ``den`` and
    ``hemi``.

    Parameters
    ----------
    item
        Annotation record.

    Returns
    -------
    dict or None
        `item`; None, after printing a message and setting ``format`` to
        None, if ``item['format']`` is missing or None.
    """

    keys = {'surface': ['res'], 'volume': ['den', 'hemi']}
    fmt = item.get('format')
    if fmt is None:
        print('Invalid value for format key; setting to "null"')
        item['format'] = None
        return

    for key in keys.get(fmt, []):
        item.pop(key, None)

    return item


def get_url(fname, project, token=None):
    """Get the OSF storage path of `fname` in the OSF project `project`.

    Parameters
    ----------
    fname
        Path of the file within the project's OSF storage.
    project
        OSF project ID.
    token
        OSF personal access token; if None, ``$NEUROMAPS_OSF_TOKEN`` is used.

    Returns
    -------
    str
        OSF storage path of `fname`, without the leading slash.

    Raises
    ------
    requests.HTTPError
        If an OSF API request fails.
    """

    url = f'https://files.osf.io/v1/resources/{project}/providers/osfstorage/'
    session = _get_session(token=token)
    path = ''
    for pathpart in fname.strip('/').split('/'):
        out = session.get(url + path)
        out.raise_for_status()
        for item in out.json()['data']:
            if item['attributes']['name'] == pathpart:
                break
        path = item['attributes']['path'][1:]

    return path


def generate_release_json(fname, output=OSFJSON, root='annotations',
                          project=None, token=None):
    """Generate the distribution JSON index of the annotations.

    The records of `fname` are completed with :func:`generate_auto_keys`,
    cleaned with :func:`clean_minimal_keys`, reduced to
    :data:`MINIMAL_KEYS` and written to `output` with :func:`write_json`.

    Parameters
    ----------
    fname
        Path to the hand-edited JSON file of records.
    output
        Path to the JSON file to write; by default the index shipped with
        lytemaps.
    root
        Key of the records in `fname`; also the directory of the files on OSF.
    project
        OSF project ID. If given, a record without a ``url`` gets
        ``[project, path]``, with the OSF storage path of the file.
    token
        OSF personal access token; if None, ``$NEUROMAPS_OSF_TOKEN`` is used.

    Returns
    -------
    str or os.PathLike
        `output`.
    """

    info = []
    for item in parse_json(fname, root=root):
        item = clean_minimal_keys(generate_auto_keys(item))
        # fetch URL for file if needed (and project is specified)
        if (item.get('fname') is not None and item.get('url') is None
                and project is not None):
            fn = os.path.join(root, item['rel_path'], item['fname'])
            item['url'] = [project, get_url(fn, project=project, token=token)]
        info.append({key: item[key] for key in MINIMAL_KEYS if key in item})
    fname = write_json(info, output, root='annotations')
    return fname

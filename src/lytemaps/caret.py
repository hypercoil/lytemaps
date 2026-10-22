# -*- coding: utf-8 -*-
"""Readers of CARET surface files."""

import re
import struct
from io import BytesIO

import nibabel as nib
import numpy as np


def read_surface_shape(fn):
    """Read a CARET surface_shape file.

    Parameters
    ----------
    fn
        Path to the surface_shape file.

    Returns
    -------
    names
        Column names, a list of ``F`` strings.
    data
        Data, an ``(N, F)`` array.
    """

    with open(fn, 'rb') as src:
        surfshape = src.read()
    msg = b'BEGIN-DATA\n'
    offset = surfshape.find(msg) + len(msg)
    header, data = surfshape[:offset].decode(), surfshape[offset:]
    n_nodes = int(re.search(r'tag-number-of-nodes (\d+)', header).group(1))
    n_cols = int(re.search(r'tag-number-of-columns (\d+)', header).group(1))
    names = re.findall(r'tag-column-name \d+ ([\S\s][^\n]*)', header)
    encoding = re.search(r'encoding (\S+)', header).group(1)
    if encoding == 'ASCII':
        data = np.loadtxt(BytesIO(data))
    else:
        data = np.asarray(struct.unpack('>' + ('f' * n_cols * n_nodes), data))
        data = data.reshape(-1, n_cols)
    return names, data


def read_coords(fn):
    """Read a CARET coords file.

    Parameters
    ----------
    fn
        Path to the coords file.

    Returns
    -------
    np.ndarray
        Vertex coordinates, ``(N, 3)``.
    """

    with open(fn, 'rb') as src:
        coords = src.read()
    msg = b'EndHeader\n'
    offset = coords.find(msg) + len(msg)
    _, data = coords[:offset].decode(), coords[offset:]
    n_nodes, = struct.unpack('>i', data[:4])
    data = np.asarray(struct.unpack('>' + 'fff' * n_nodes, data[4:]))
    data = data.reshape(-1, 3)
    return data


def read_topo(fn):
    """Read a CARET topo file.

    Parameters
    ----------
    fn
        Path to the topo file.

    Returns
    -------
    np.ndarray
        Triangles as vertex indices, ``(T, 3)``.

    Raises
    ------
    ValueError
        If the file is in the format older than ``tag-version 1``.
    """

    with open(fn, 'rb') as src:
        topo = src.read()
    msg = b'tag-version 1\n'
    if msg not in topo:
        raise ValueError('Cannot load topology data in old format')
    offset = topo.find(msg) + len(msg)
    header, data = topo[:offset].decode(), topo[offset:]
    encoding = re.search(r'encoding (\S+)', header).group(1)
    if encoding == "ASCII":
        data = np.loadtxt(BytesIO('\n'.join(data.split('\n')[1:])))
    else:
        n_nodes, = struct.unpack('>i', data[:4])
        data = np.asarray(struct.unpack('>' + 'iii' * n_nodes, data[4:]))
        data = data.reshape(-1, 3)
    return data


def read_deform_map(fn):
    """Read a CARET deform_map file.

    Parameters
    ----------
    fn
        Path to the deform_map file.

    Returns
    -------
    nodes
        Indices of the three neighbouring source vertices of each target
        vertex, ``(N, 3)``.
    barycentric
        Barycentric coordinates of each target vertex in those vertices,
        ``(N, 3)``.
    """

    with open(fn, 'rb') as src:
        deform = src.read()
    msg = b'DATA-START\n'
    offset = deform.find(msg) + len(msg)
    header, data = deform[:offset].decode(), deform[offset:]
    encoding = re.search(r'encoding (\S+)', header).group(1)
    if encoding == 'ASCII':
        data = np.loadtxt(BytesIO(data))
    else:
        n_nodes, = struct.unpack('>i', data[:4])
        data = np.asarray(struct.unpack('>' + 'iiifff' * n_nodes, data[4:]))
        data = data.reshape(-1, 6)
    nodes, barycentric = data[:, :3].astype(int), data[:, 3:]
    return nodes, barycentric


def apply_deform_map(source, deformation, method='nearest'):
    """Project the GIFTI map `source` through the CARET `deformation` map.

    Parameters
    ----------
    source
        Path to the GIFTI file to deform.
    deformation
        Path to the deform_map file.
    method
        ``'nearest'``: each target vertex takes the value of the first of its
        neighbouring source vertices. No other method is currently
        implemented.

    Returns
    -------
    np.ndarray
        `source` data on the target surface, ``(N,)``.

    Raises
    ------
    ValueError
        If `method` is not ``'nearest'``.
    """

    methods = {'nearest'}
    if method not in methods:
        raise ValueError(f'Invalid method {method}. Must be one of {methods}')

    nodes, bary = read_deform_map(deformation)
    data = nib.load(source).agg_data()

    if method == 'average':  # FIXME: this is wrong.
        projected = np.sum(data[nodes] * bary, axis=1)
    elif method == 'nearest':
        projected = data[nodes[:, 0]]

    return projected

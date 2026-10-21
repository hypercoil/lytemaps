# -*- coding: utf-8 -*-
"""Readers of CIVET surfaces and surface maps, and resampling between them."""

import os

import numpy as np

from .points import get_shared_triangles, which_triangle


def read_civet_surf(fname):
    """Read a CIVET ``.obj`` surface mesh.

    Parameters
    ----------
    fname
        Path to the ``.obj`` file.

    Returns
    -------
    vertices
        Vertex coordinates, ``(N, 3)``.
    triangles
        Triangles as vertex indices, ``(T, 3)``.
    """

    k, polygons = 0, []
    with open(fname, 'r') as src:
        n_vert = int(src.readline().split()[6])
        vertices = np.zeros((n_vert, 3))
        for i, line in enumerate(src):
            if i < n_vert:
                vertices[i] = [float(i) for i in line.split()]
            elif i >= (2 * n_vert) + 5:
                if not line.strip():
                    k = 1
                elif k == 1:
                    polygons.extend([int(i) for i in line.split()])

    triangles = np.reshape(np.asarray(polygons), (-1, 3))

    return vertices, triangles


def read_surfmap(surfmap):
    """Read a CIVET surface mapping file.

    Each row maps a control vertex of the target surface into a triangle of
    the source surface, given by the edge ``(v0, v1)`` and barycentric
    weights.

    Parameters
    ----------
    surfmap
        Path to the surface mapping file.

    Returns
    -------
    control
        Control vertex indices on the target surface, ``(N,)``.
    v0, v1
        Vertex indices of a source edge, ``(N,)`` each.
    t
        Barycentric weights, ``(N, 3)``; each row sums to 1.
    """

    control, v0, v1, t1, t2 = np.loadtxt(surfmap, skiprows=4).T
    control = control.astype(int)
    v0 = v0.astype(int)
    v1 = v1.astype(int)
    t0 = 1 - t1 - t2

    return control, v0, v1, np.column_stack((t0, t1, t2))


def resample_surface_map(source, morph, target, surfmap):
    """Resample `morph` from the `source` surface to the `target` surface.

    Parameters
    ----------
    source
        Source surface: a path to a CIVET ``.obj`` file, or a
        ``(vertices, triangles)`` pair.
    morph
        Per-vertex data on `source`: a path to a text file, or an ``(N,)``
        array.
    target
        Target surface: a path to a CIVET ``.obj`` file, or a
        ``(vertices, triangles)`` pair.
    surfmap
        CIVET surface mapping from `source` to `target`: a path, or the
        return of :func:`read_surfmap`.

    Returns
    -------
    np.ndarray
        `morph` on `target`.

    Raises
    ------
    ValueError
        If `morph` and `source`, or `surfmap` and `target`, differ in the
        number of vertices.
    """

    if isinstance(source, (str, os.PathLike)):
        source = read_civet_surf(source)
    if isinstance(morph, (str, os.PathLike)):
        morph = np.loadtxt(morph)
    if len(morph) != len(source[0]):
        raise ValueError('Provided `morph` file has different number of '
                         'vertices from provided `source` surface')

    if isinstance(target, (str, os.PathLike)):
        target = read_civet_surf(target)
    if isinstance(surfmap, (str, os.PathLike)):
        surfmap = read_surfmap(surfmap)
    if len(surfmap[0]) != len(target[0]):
        raise ValueError('Provided `target` surface has different number of '
                         'vertices from provided `surfmap` transformation.')

    source_tris = get_shared_triangles(source[1])
    resampled = np.zeros_like(morph)
    for (control, v0, v1, t) in zip(*surfmap):
        tris = source_tris[(v0, v1) if v0 < v1 else (v1, v0)]
        point, verts = target[0][control], source[0][tris]
        idx = which_triangle(point, verts)
        if idx is None:
            idx = np.argmin(np.linalg.norm(point - verts[:, -1], axis=1))
        resampled[control] = np.sum(morph[[v0, v1, tris[idx][-1]]] * t)

    return resampled

# -*- coding: utf-8 -*-
"""Geometry and graph operations on triangle meshes."""

import numpy as np
from joblib import Parallel, delayed
from scipy import ndimage, sparse

from .images import PARCIGNORE, load_gifti, relabel_gifti


def point_in_triangle(point, triangle, return_pdist=True):
    """Check whether the projection of `point` falls inside `triangle`.

    Parameters
    ----------
    point
        Point coordinates, ``(3,)``.
    triangle
        Vertex coordinates of the triangle, ``(3, 3)``.
    return_pdist
        If True, also return a measure of the distance to the plane.

    Returns
    -------
    inside
        True if `point`, projected onto the plane of `triangle`, lies inside
        it.
    pdist
        Absolute triple product of `point` with two edges of `triangle`,
        proportional to the distance of `point` from the plane of `triangle`;
        returned if `return_pdist`.
    """

    A, B, C = triangle
    v0 = C - A
    v1 = B - A
    v2 = point - A

    dot00 = np.dot(v0, v0)
    dot01 = np.dot(v0, v1)
    dot02 = np.dot(v0, v2)
    dot11 = np.dot(v1, v1)
    dot12 = np.dot(v1, v2)

    denom = 1 / (dot00 * dot11 - dot01 * dot01)
    u = (dot11 * dot02 - dot01 * dot12) * denom
    v = (dot00 * dot12 - dot01 * dot02) * denom
    inside = (u >= 0) and (v >= 0) and (u + v < 1)

    if return_pdist:
        return inside, np.abs(v2 @ np.cross(v1, v0))

    return inside


def which_triangle(point, triangles):
    """Find which of `triangles` contains `point`.

    Parameters
    ----------
    point
        Point coordinates, ``(3,)``.
    triangles
        Vertex coordinates of `N` triangles, ``(N, 3, 3)``.

    Returns
    -------
    int or None
        Index of the triangle that contains the projection of `point` and is
        nearest its plane; None if no triangle contains it.
    """

    idx, planar = None, np.inf
    for n, tri in enumerate(triangles):
        inside, pdist = point_in_triangle(point, tri)
        if pdist < planar and inside:
            idx, planar = n, pdist

    return idx


def _get_edges(faces):
    """Get the three edges of each face, with sorted vertex indices.

    Parameters
    ----------
    faces
        Triangles as vertex indices, ``(F, 3)``.

    Returns
    -------
    np.ndarray
        Edges, ``(3F, 2)``, duplicates included.
    """

    faces = np.asarray(faces)
    edges = np.sort(faces[:, [0, 1, 1, 2, 2, 0]].reshape((-1, 2)), axis=1)

    return edges


def get_shared_triangles(faces):
    """Map each edge shared by two triangles to those triangles.

    Parameters
    ----------
    faces
        Triangles as vertex indices, ``(F, 3)``.

    Returns
    -------
    dict
        Maps each shared edge, a sorted pair of vertex indices, to a
        ``(2, 3)`` array of the vertex indices of its two triangles, with the
        vertex not on the edge last.
    """

    # first generate the list of edges for the provided faces and the
    # index of the face of each edge (each face index repeated three times,
    # one per direct edge of the face)
    edges = _get_edges(faces)
    edges_face = np.repeat(np.arange(len(faces)), 3)

    # every edge appears twice in a watertight surface; find the indices of
    # each duplicated edge in `edges` (len(edges) // 2 rows for a watertight
    # surface)
    order = np.lexsort(edges.T[::-1])
    edges_sorted = edges[order]
    dupe = np.any(edges_sorted[1:] != edges_sorted[:-1], axis=1)
    dupe_idx = np.append(0, np.nonzero(dupe)[0] + 1)
    start_ok = np.diff(np.concatenate((dupe_idx, [len(edges_sorted)]))) == 2
    groups = np.tile(dupe_idx[start_ok].reshape(-1, 1), 2)
    edge_groups = order[groups + np.arange(2)]

    # now, get the indices of the faces that participate in these duplicate
    # edges, as well as the edges themselves
    adjacency = edges_face[edge_groups]
    nondegenerate = adjacency[:, 0] != adjacency[:, 1]
    adjacency = np.sort(adjacency[nondegenerate], axis=1)
    adjacency_edges = edges[edge_groups[:, 0][nondegenerate]]

    # the non-shared vertex index is the same shape as adjacency, holding
    # vertex indices vs face indices
    indirect_edges = np.zeros(adjacency.shape, dtype=np.int32) - 1

    # loop through the two columns of adjacency
    for i, fid in enumerate(adjacency.T):
        # faces from the current column of adjacency
        face = faces[fid]
        # get index of vertex not included in shared edge
        unshared = np.logical_not(np.logical_or(
            face == adjacency_edges[:, 0].reshape(-1, 1),
            face == adjacency_edges[:, 1].reshape(-1, 1)))
        # each row should have one "uncontained" vertex; ignore degenerates
        row_ok = unshared.sum(axis=1) == 1
        unshared[~row_ok, :] = False
        indirect_edges[row_ok, i] = face[unshared]

    # get vertex coordinates of triangles pairs with shared edges, ordered
    # such that the non-shared vertex is always _last_ among the trio
    shared = np.sort(face[np.logical_not(unshared)].reshape(-1, 1, 2), axis=-1)
    shared = np.repeat(shared, 2, axis=1)
    triangles = np.concatenate((shared, indirect_edges[..., None]), axis=-1)

    return dict(zip(map(tuple, adjacency_edges), triangles))


def get_direct_edges(vertices, faces):
    """Get the unique direct edges of a mesh and their lengths.

    Parameters
    ----------
    vertices
        Vertex coordinates, ``(N, 3)``.
    faces
        Triangles as vertex indices, ``(F, 3)``.

    Returns
    -------
    edges
        Vertex indices of the edges, ``(E, 2)``.
    weights
        Euclidean lengths of the edges, ``(E,)``.
    """

    edges = np.unique(_get_edges(faces), axis=0)
    weights = np.linalg.norm(np.diff(vertices[edges], axis=1), axis=-1)
    return edges, weights.squeeze()


def get_indirect_edges(vertices, faces):
    """Get the indirect edges of a mesh and their lengths across the surface.

    An indirect edge joins the two vertices opposite a shared edge. Its length
    is the path from one vertex to the other through the midpoint of the feet
    of their perpendiculars on the shared edge.

    Parameters
    ----------
    vertices
        Vertex coordinates, ``(N, 3)``.
    faces
        Triangles as vertex indices, ``(F, 3)``.

    Returns
    -------
    edges
        Vertex indices of the indirect edges, ``(E, 2)``.
    weights
        Lengths of the indirect edges, ``(E,)``.
    """

    # after trimesh (https://github.com/mikedh/trimesh, MIT licence)
    triangles = np.stack(list(get_shared_triangles(faces).values()), axis=0)
    indirect_edges = triangles[..., -1]

    # `A.shape`: (3, N, 2) corresponding to (xyz coords, edges, triangle pairs)
    A, B, V = vertices[triangles].transpose(2, 3, 0, 1)

    # calculate the xyz coordinates of the foot of each triangle, where the
    # base is the shared edge
    # that is, we're trying to calculate F in the equation `VF = VB - (w * BA)`
    # where `VF`, `VB`, and `BA` are vectors, and `w = (AB * VB) / (AB ** 2)`
    w = (np.sum((A - B) * (V - B), axis=0, keepdims=True)
         / np.sum((A - B) ** 2, axis=0, keepdims=True))
    feet = B - (w * (B - A))
    # calculate coordinates of midpoint b/w the feet of each pair of triangles
    midpoints = (np.sum(feet.transpose(1, 2, 0), axis=1) / 2)[:, None]
    # calculate Euclidean distance between non-shared vertices and midpoints
    # and add distances together for each pair of triangles
    norms = np.linalg.norm(vertices[indirect_edges] - midpoints, axis=-1)
    weights = np.sum(norms, axis=-1)

    # The weights are inexact for triangle pairs where either triangle has an
    # angle above 90 degrees at the shared edge: the midpoint then lies
    # outside the shared edge, and an exact weight would need the
    # neighbouring triangles. Such pairs are a minority, and the error is
    # about 0.001 mm.
    return indirect_edges, weights


def make_surf_graph(vertices, faces, mask=None):
    """Construct the weighted graph of the direct and indirect edges of a mesh.

    The weights are the edge lengths of :func:`get_direct_edges` and
    :func:`get_indirect_edges`; shortest paths on the graph approximate
    geodesic distances.

    Parameters
    ----------
    vertices
        Vertex coordinates, ``(N, 3)``.
    faces
        Triangles as vertex indices, ``(F, 3)``.
    mask
        Boolean, ``(N,)``; edges with a vertex where `mask` is True are
        removed.

    Returns
    -------
    scipy.sparse.csr_matrix
        Weighted adjacency matrix, ``(N, N)``, with each edge stored once.

    Raises
    ------
    ValueError
        If `mask` and `vertices` differ in length.
    """

    if mask is not None and len(mask) != len(vertices):
        raise ValueError('Supplied `mask` array has different number of '
                         'vertices than supplied `vertices`.')

    # get all (direct + indirect) edges from surface
    direct_edges, direct_weights = get_direct_edges(vertices, faces)
    indirect_edges, indirect_weights = get_indirect_edges(vertices, faces)
    edges = np.row_stack((direct_edges, indirect_edges))
    weights = np.hstack((direct_weights, indirect_weights))

    # remove edges that include a vertex in `mask`
    if mask is not None:
        idx, = np.where(mask)
        mask = ~np.any(np.isin(edges, idx), axis=1)
        edges, weights = edges[mask], weights[mask]

    # construct our graph on which to calculate shortest paths
    return sparse.csr_matrix((np.squeeze(weights), (edges[:, 0], edges[:, 1])),
                             shape=(len(vertices), len(vertices)))


def _get_graph_distance(vertex, graph, labels=None):
    """Get shortest-path distances from `vertex` to every vertex of `graph`.

    Parameters
    ----------
    vertex
        Index of the source vertex.
    graph
        Weighted adjacency matrix, ``(N, N)``.
    labels
        Parcel label of each vertex, ``(N,)``. If given, the distances are
        averaged within each label, `vertex` excluded.

    Returns
    -------
    np.ndarray
        Distances, ``(1, N)``, or ``(L,)`` per label; float32.
    """

    dist = sparse.csgraph.dijkstra(graph, directed=False, indices=[vertex])

    if labels is not None:
        dist = ndimage.mean(input=np.delete(dist, vertex),
                            labels=np.delete(labels, vertex),
                            index=np.unique(labels))

    return dist.astype('float32')


def get_surface_distance(surface, parcellation=None, medial=None,
                         medial_labels=None, drop=None, n_proc=1):
    """Compute geodesic distances between the vertices or parcels of `surface`.

    Distances are shortest paths on the graph of :func:`make_surf_graph`;
    paths cannot cross the medial wall when it is given.

    Parameters
    ----------
    surface
        Path to the GIFTI surface.
    parcellation
        Path to a GIFTI label file on `surface`. If given, the distance between
        two parcels is the average distance between their vertices, and the
        parcels in `drop` (and the background) are excluded.
    medial
        Path to a GIFTI file that is 0 on the medial wall.
    medial_labels
        Names of parcels of `parcellation` that form the medial wall; they are
        added to `drop`.
    drop
        Names of parcels to exclude; :data:`~lytemaps.images.PARCIGNORE`, the
        usual medial-wall labels, if None.
    n_proc
        Number of parallel jobs (``joblib``; negative counts from the number
        of CPUs).

    Returns
    -------
    np.ndarray
        Distances, ``(N, N)`` between vertices, or ``(P, P)`` between the
        remaining parcels.
    """

    if drop is None:
        drop = PARCIGNORE

    if medial_labels is not None:
        if isinstance(medial_labels, str):
            medial_labels = [medial_labels]
        drop = set(drop + list(medial_labels))

    vert, faces = load_gifti(surface).agg_data()
    n_vert = vert.shape[0]
    labels, mask = None, np.zeros(n_vert, dtype=bool)

    # get data from parcellation / medial wall files if provided
    if medial is not None:
        mask = np.logical_not(load_gifti(medial).agg_data().astype(bool))
    if parcellation is not None:
        parcellation, = relabel_gifti(parcellation, background=drop)
        labels = load_gifti(parcellation).agg_data()
        mask[labels == 0] = True

    # calculate distance from each vertex to all other vertices
    graph = make_surf_graph(vert, faces, mask=mask)
    dist = np.row_stack(Parallel(n_jobs=n_proc, max_nbytes=None)(
        delayed(_get_graph_distance)(n, graph, labels) for n in range(n_vert)
    ))

    # average distance for all vertices within a parcel + set diagonal to 0
    if labels is not None:
        dist = np.row_stack([
            dist[labels == lab].mean(axis=0) for lab in np.unique(labels)
        ])
        dist[np.diag_indices_from(dist)] = 0
        dist = dist[1:, 1:]

    # remove distances for parcels that we aren't interested in
    return dist


def _geodesic_parcel_centroid(vertices, faces, inds):
    """Find the parcel vertex with least mean geodesic distance to the others.

    Parameters
    ----------
    vertices
        Vertex coordinates, ``(N, 3)``.
    faces
        Triangles as vertex indices, ``(F, 3)``.
    inds
        Indices of the vertices of the parcel, ``(R,)``.

    Returns
    -------
    np.ndarray
        Coordinates of the centroid vertex, ``(3,)``.
    """

    mask = np.ones(len(vertices), dtype=bool)
    mask[inds] = False
    mat = make_surf_graph(vertices, faces, mask=mask)
    paths = sparse.csgraph.dijkstra(mat, directed=False, indices=inds)[:, inds]

    # the selected vertex is the one with the minimum average shortest path
    # to the other vertices in the parcel
    roi = vertices[inds[paths.mean(axis=1).argmin()]]

    return roi

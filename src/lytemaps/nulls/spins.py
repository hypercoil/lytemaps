# -*- coding: utf-8 -*-
"""Spatial rotation (spin) null models."""

import warnings
from pathlib import Path

import numpy as np
from scipy import optimize, spatial

try:  # scipy >= 1.8.0
    from scipy.ndimage._measurements import _stats, labeled_comprehension
except ImportError:  # scipy < 1.8.0
    from scipy.ndimage.measurements import _stats, labeled_comprehension

from ..images import PARCIGNORE, load_gifti
from ..points import _geodesic_parcel_centroid
from ..utils import check_random_state


def load_spins(fn, n_perm=None):
    """Load spins from `fn`.

    Parameters
    ----------
    fn
        Path to a CSV file of spins (a ``.npy`` file of the same stem is
        preferred if present and memory-mapped), or an array of spins.
    n_perm
        If given, keep only the first `n_perm` spins.

    Returns
    -------
    np.ndarray
        Spins, ``(N, P)``, int32 when read from CSV.
    """

    try:
        npy = Path(fn).with_suffix('.npy')
        if npy.exists():
            spins = np.load(npy, allow_pickle=False, mmap_mode='c')
        else:
            spins = np.loadtxt(fn, delimiter=',', dtype='int32')
    except TypeError:
        spins = np.asarray(fn, dtype='int32')

    if n_perm is not None:
        spins = spins[..., :n_perm]

    return spins


def get_parcel_centroids(surfaces, parcellation=None, method='surface',
                         drop=None):
    """Return the centroid coordinates of the parcels of `parcellation`.

    Parameters
    ----------
    surfaces
        Paths to the ``(L, R)`` GIFTI surfaces on which to rotate, usually
        spheres.
    parcellation
        Paths to the ``(L, R)`` GIFTI label files. If None, the vertex
        coordinates of `surfaces` are returned.
    method
        Centroid of each parcel:

        - ``'average'``: the mean coordinates of its vertices, which need not
          lie on the surface;
        - ``'surface'``: the vertex nearest (Euclidean) to that mean;
        - ``'geodesic'``: the vertex with the least mean geodesic distance to
          the other vertices of the parcel; slower, notably on dense meshes.
    drop
        Names of labels whose parcels are skipped;
        :data:`~lytemaps.images.PARCIGNORE` if None.

    Returns
    -------
    centroids
        Centroid coordinates, ``(N, 3)``.
    hemiid
        Hemisphere of each centroid, ``(N,)``: 0 left, 1 right.

    Raises
    ------
    ValueError
        If `method` is not valid.
    """

    methods = ['average', 'surface', 'geodesic']
    if method not in methods:
        raise ValueError('Provided method for centroid calculation {} is '
                         'invalid. Must be one of {}'.format(methods, methods))

    if drop is None:
        drop = PARCIGNORE
    if parcellation is None:
        parcellation = (None, None)

    centroids, hemiid = [], []
    for n, (parc, surf) in enumerate(zip(parcellation, surfaces)):
        vertices, faces = load_gifti(surf).agg_data()
        if parc is not None:
            labels = load_gifti(parc).agg_data()
            labeltable = load_gifti(parc).labeltable.get_labels_as_dict()

            for lab in np.unique(labels):
                if labeltable.get(lab) in drop:
                    continue

                mask = labels == lab
                if method in ('average', 'surface'):
                    roi = np.atleast_2d(vertices[mask].mean(axis=0))
                    if method == 'surface':  # find closest vertex on surf
                        idx = np.argmin(spatial.distance_matrix(vertices, roi),
                                        axis=0)[0]
                        roi = vertices[idx]
                elif method == 'geodesic':
                    inds, = np.where(mask)
                    roi = _geodesic_parcel_centroid(vertices, faces, inds)

                centroids.append(roi)
                hemiid.append(n)
        else:
            centroids.append(vertices)
            hemiid.extend([n] * len(vertices))

    return np.row_stack(centroids), np.asarray(hemiid)


def _gen_rotation(seed=None):
    """Generate a random rotation and its mirror image across the Y-Z plane.

    Parameters
    ----------
    seed
        ``None``, an int or a ``np.random.RandomState``.

    Returns
    -------
    rotate_l, rotate_r
        Rotation matrices of the left and right hemispheres, ``(3, 3)``.
    """

    rs = check_random_state(seed)

    # for reflecting across Y-Z plane
    reflect = np.array([[-1, 0, 0], [0, 1, 0], [0, 0, 1]])

    # generate rotation for left
    rotate_l, temp = np.linalg.qr(rs.normal(size=(3, 3)))
    rotate_l = rotate_l @ np.diag(np.sign(np.diag(temp)))
    if np.linalg.det(rotate_l) < 0:
        rotate_l[:, 0] = -rotate_l[:, 0]

    # reflect the left rotation across Y-Z plane
    rotate_r = reflect @ rotate_l @ reflect

    return rotate_l, rotate_r


def gen_spinsamples(coords, hemiid, n_rotate=1000, check_duplicates=True,
                    method='original', seed=None, verbose=False,
                    return_cost=False):
    """Generate a resampling array for `coords` by random rotations (spins).

    By the method of :cite:`alexanderbloch2018testing`, modified after
    [ST2]_ and [ST3]_, random rotations are applied to `coords` to generate a
    resampling array that preserves the spatial embedding. Rotations are
    generated for one hemisphere and mirrored across the Y-Z plane for the
    other.

    Because `coords` are sampled irregularly, a rotation can resample with
    replacement rather than permute; denser `coords` or the ``'vasa'`` and
    ``'hungarian'`` methods reduce this (see Notes).

    Parameters
    ----------
    coords
        Coordinates on a sphere of the `N` vertices or parcels, ``(N, 3)``.
    hemiid
        Hemisphere of each coordinate, ``(N,)``: 0 left, 1 right.
    n_rotate
        Number of rotations.
    check_duplicates
        If True, a rotation that repeats an earlier one, or the identity, is
        redrawn, up to 500 times; this can increase the runtime.
    method
        Assignment of each original coordinate to a rotated one:

        - ``'original'``: the nearest rotated coordinate
          :cite:`alexanderbloch2018testing`, with possible repeats;
        - ``'vasa'``: greedily, the coordinate whose nearest rotated neighbour
          is farthest first, without repeats :cite:`vasa2017adolescent`;
        - ``'hungarian'``: the assignment of least total distance, without
          repeats (Hungarian algorithm); the slowest.

        ``'vasa'`` and ``'hungarian'`` compute the full ``(N, N)`` distance
        matrix, which is impractical at vertex resolution.
    seed
        ``None``, an int or a ``np.random.RandomState``. An int seeds every
        rotation identically, so that all spins are the same; for distinct,
        reproducible spins pass a ``RandomState``.
    verbose
        If True, print progress.
    return_cost
        If True, also return the cost.

    Returns
    -------
    spinsamples
        Resampling indices, ``(N, n_rotate)``.
    cost
        Euclidean distance of each reassignment, ``(N, n_rotate)``; returned
        if `return_cost`.

    Raises
    ------
    ValueError
        If `coords` is not ``(N, 3)``, `hemiid` is not ``(N,)`` with values in
        ``{0, 1}``, or `method` is not valid.

    Warns
    -----
    UserWarning
        If `check_duplicates` and a unique rotation is not found in 500 draws.

    Notes
    -----
    With ``method='original'``, each coordinate is assigned the nearest
    rotated coordinate, which can assign one coordinate to several:

        >>> from lytemaps.nulls.spins import gen_spinsamples
        >>> coords = [[0, 0, 1], [1, 0, 0], [0, 0, 1], [1, 0, 0]]
        >>> hemi = [0, 0, 1, 1]
        >>> gen_spinsamples(coords, hemi, n_rotate=1, seed=1,
        ...                 check_duplicates=False)
        array([[0],
               [0],
               [2],
               [3]])

    ``'vasa'`` and ``'hungarian'`` give a permutation, in which every index
    appears exactly once:

        >>> gen_spinsamples(coords, hemi, n_rotate=1, seed=1,
        ...                 method='vasa', check_duplicates=False)
        array([[1],
               [0],
               [2],
               [3]])
        >>> gen_spinsamples(coords, hemi, n_rotate=1, seed=1,
        ...                 method='hungarian', check_duplicates=False)
        array([[0],
               [1],
               [2],
               [3]])

    :cite:`alexanderbloch2018testing` shows that the default suffices in most
    cases. The original MATLAB implementation is [ST5]_.

    References
    ----------
    .. [ST2] Blaser, R., & Fryzlewicz, P. (2016). Random Rotation Ensembles.
       Journal of Machine Learning Research, 17(4), 1-26.

    .. [ST3] Lefèvre, J., Pepe, A., Muscato, J., De Guio, F., Girard, N.,
       Auzias, G., & Germanaud, D. (2018). SPANOL (SPectral ANalysis of Lobes):
       A Spectral Clustering Framework for Individual and Group Parcellation of
       Cortical Surfaces in Lobes. Frontiers in Neuroscience, 12, 354.

    .. [ST5] https://github.com/spin-test/spin-test
    """

    methods = ['original', 'vasa', 'hungarian']
    if method not in methods:
        raise ValueError('Provided method "{}" invalid. Must be one of {}.'
                         .format(method, methods))

    seed = check_random_state(seed)

    coords = np.asanyarray(coords)
    hemiid = np.squeeze(np.asanyarray(hemiid, dtype='int8'))

    # check supplied coordinate shape
    if coords.shape[-1] != 3 or coords.squeeze().ndim != 2:
        raise ValueError('Provided `coords` must be of shape (N, 3), not {}'
                         .format(coords.shape))

    # ensure hemisphere designation array is correct
    if hemiid.ndim != 1:
        raise ValueError('Provided `hemiid` array must be one-dimensional.')
    if len(coords) != len(hemiid):
        raise ValueError('Provided `coords` and `hemiid` must have the same '
                         'length. Provided lengths: coords = {}, hemiid = {}'
                         .format(len(coords), len(hemiid)))
    if np.max(hemiid) > 1 or np.min(hemiid) < 0:
        raise ValueError('Hemiid must have values in {0, 1} denoting left and '
                         'right hemisphere coordinates, respectively. '
                         + 'Provided array contains values: {}'
                         .format(np.unique(hemiid)))

    # empty array to store resampling indices
    spinsamples = np.zeros((len(coords), n_rotate), dtype=int)
    cost = np.zeros((len(coords), n_rotate))
    inds = np.arange(len(coords), dtype=int)

    # generate rotations and resampling array!
    msg, warned = '', False
    for n in range(n_rotate):
        count, duplicated = 0, True

        if verbose:
            msg = 'Generating spin {:>5} of {:>5}'.format(n, n_rotate)
            print(msg, end='\r', flush=True)

        while duplicated and count < 500:
            count, duplicated = count + 1, False
            resampled = np.zeros(len(coords), dtype='int32')

            # rotate each hemisphere separately
            for h, rot in enumerate(_gen_rotation(seed=seed)):
                hinds = (hemiid == h)
                coor = coords[hinds]
                if len(coor) == 0:
                    continue

                # if we need an "exact" mapping (i.e., each node needs to be
                # assigned EXACTLY once) then we have to calculate the full
                # distance matrix which is a nightmare with respect to memory
                # for anything that isn't parcellated data.
                # that is, don't do this with vertex coordinates!
                if method == 'vasa':
                    dist = spatial.distance_matrix(coor, coor @ rot)
                    # min of max a la Vasa et al., 2018
                    col = np.zeros(len(coor), dtype='int32')
                    for r in range(len(dist)):
                        # find parcel whose closest neighbor is farthest away
                        # overall; assign to that
                        row = dist.min(axis=1).argmax()
                        col[row] = dist[row].argmin()
                        cost[inds[hinds][row], n] = dist[row, col[row]]
                        # set to -inf and inf so they can't be assigned again
                        dist[row] = -np.inf
                        dist[:, col[row]] = np.inf
                # optimization of total cost using Hungarian algorithm. this
                # may result in certain parcels having higher cost than with
                # `method='vasa'` but should always result in the total cost
                # being lower #tradeoffs
                elif method == 'hungarian':
                    dist = spatial.distance_matrix(coor, coor @ rot)
                    row, col = optimize.linear_sum_assignment(dist)
                    cost[hinds, n] = dist[row, col]
                # if nodes can be assigned multiple targets, we can simply use
                # the absolute minimum of the distances (no optimization
                # required) which is _much_ lighter on memory
                # huge thanks to https://stackoverflow.com/a/47779290 for this
                # memory-efficient method
                elif method == 'original':
                    dist, col = spatial.cKDTree(coor @ rot).query(coor, 1)
                    cost[hinds, n] = dist

                resampled[hinds] = inds[hinds][col]

            # if we want to check for duplicates ensure that we don't have any
            if check_duplicates:
                if np.any(np.all(resampled[:, None] == spinsamples[:, :n], 0)):
                    duplicated = True
                # if our "spin" is identical to the input then that's no good
                elif np.all(resampled == inds):
                    duplicated = True

        # if we broke out because we tried 500 rotations and couldn't generate
        # a new one, warn that we're using duplicate rotations and give up.
        # this should only be triggered if check_duplicates is set to True
        if count == 500 and not warned:
            warnings.warn('Duplicate rotations used. Check resampling array '
                          'to determine real number of unique permutations.')
            warned = True

        spinsamples[:, n] = resampled

    if verbose:
        print(' ' * len(msg) + '\b' * len(msg), end='', flush=True)

    if return_cost:
        return spinsamples, cost

    return spinsamples


def spin_parcels(surfaces, parcellation, method='surface', n_rotate=1000,
                 spins=None, verbose=False, **kwargs):
    """Rotate the parcels of `parcellation` and reassign them by overlap.

    The vertex labels are rotated, and each parcel is assigned the label that
    overlaps it most after rotation.

    Parameters
    ----------
    surfaces
        Paths to the ``(L, R)`` GIFTI surfaces on which to rotate, usually
        spheres.
    parcellation
        Paths to the ``(L, R)`` GIFTI label files on `surfaces`.
    method
        Checked as in :func:`get_parcel_centroids`, but without effect:
        rotations are generated at the vertices of `surfaces`.
    n_rotate
        Number of rotations.
    spins
        Precomputed vertex spins, an array or a path (see :func:`load_spins`);
        generated with :func:`gen_spinsamples` if None.
    verbose
        If True, print progress.
    **kwargs
        Passed to :func:`gen_spinsamples`, such as ``seed`` and
        ``return_cost``.

    Returns
    -------
    regions
        Resampling indices of the `P` parcels, ``(P, n_rotate)``; -1 for a
        parcel that rotated entirely into the background.
    cost
        As in :func:`gen_spinsamples`; returned if ``return_cost`` is passed.

    Raises
    ------
    ValueError
        If `parcellation` and the spins differ in vertex count.
    """

    def overlap(vals):
        """Return the commonest positive value in `vals` less 1, or -1."""
        vals = np.asarray(vals)
        vals, counts = np.unique(vals[vals > 0], return_counts=True)
        try:
            return vals[counts.argmax()] - 1
        except ValueError:
            return -1

    # get vertex-level labels (set drop labels to - values)
    vertices = np.hstack([
        load_gifti(parc).agg_data() for parc in parcellation
    ])
    labels = np.unique(vertices)
    mask = labels != 0

    # get spins + cost (if requested)
    if spins is None:
        coords, hemiid = get_parcel_centroids(surfaces, method=method)
        spins = gen_spinsamples(coords, hemiid, n_rotate=n_rotate,
                                verbose=verbose, **kwargs)
        if kwargs.get('return_cost'):
            spins, cost = spins
    spins = load_spins(spins)

    if len(vertices) != len(spins):
        raise ValueError('Provided annotation files have a different '
                         'number of vertices than the specified fsaverage '
                         'surface.\n    ANNOTATION: {} vertices\n     '
                         'FSAVERAGE:  {} vertices'
                         .format(len(vertices), len(spins)))

    # spin and assign regions based on max overlap
    regions = np.zeros((len(labels[mask]), n_rotate), dtype='int32')
    for n in range(n_rotate):
        if verbose:
            msg = f'Calculating parcel overlap: {n:>5}/{n_rotate}'
            print(msg, end='\b' * len(msg), flush=True)
        regions[:, n] = labeled_comprehension(vertices[spins[:, n]], vertices,
                                              labels, overlap, int, -1)[mask]

    if kwargs.get('return_cost'):
        return regions, cost

    return regions


def parcels_to_vertices(data, parcellation):
    """Project the parcellated `data` to the vertices of `parcellation`.

    Parameters
    ----------
    data
        Parcellated data, ``(P,)`` or ``(P, K)``, ordered by label, left
        hemisphere first.
    parcellation
        Paths to the GIFTI label files, ``(L, R)``.

    Returns
    -------
    np.ndarray
        Vertex data, ``(N,)`` or ``(N, K)``; ``nan`` on the background (label
        0).

    Raises
    ------
    ValueError
        If the number of parcels differs from the length of `data`.
    """

    data = np.vstack(data).astype(float)
    vertices = np.hstack([
        load_gifti(parc).agg_data() for parc in parcellation
    ])
    expected = np.unique(vertices)[1:].size
    n_vert = vertices.shape[0]
    if expected != len(data):
        raise ValueError('Number of parcels in provided annotation files '
                         'differs from size of parcellated data array.\n'
                         '    EXPECTED: {} parcels\n'
                         '    RECEIVED: {} parcels'
                         .format(expected, len(data)))

    projected = np.zeros((n_vert, data.shape[-1]), dtype=data.dtype)
    n_vert = 0
    for parc in parcellation:
        labels = load_gifti(parc).agg_data().astype('int')
        currdata = np.append([[np.nan]], data, axis=0)
        projected[n_vert:n_vert + len(labels), :] = currdata[labels, :]
        n_vert += len(labels)

    return np.squeeze(projected)


def vertices_to_parcels(data, parcellation, background=None):
    """Average the vertex-level `data` within each parcel of `parcellation`.

    Vertices that are ``nan`` or equal to `background` are ignored; a parcel
    with no other vertex is ``nan``.

    Parameters
    ----------
    data
        Vertex data, ``(N,)`` or ``(N, K)``, left hemisphere first.
    parcellation
        Paths to the GIFTI label files, ``(L, R)``.
    background
        Value ignored besides ``nan``.

    Returns
    -------
    np.ndarray
        Parcel averages, ``(P,)`` or ``(P, K)``, background label excluded.

    Raises
    ------
    ValueError
        If the number of vertices differs from the length of `data`.
    """

    data = np.vstack(data)

    if background is not None:
        data[data == background] = np.nan

    vertices = np.hstack([
        load_gifti(parc).agg_data() for parc in parcellation
    ])
    n_parc = np.unique(vertices).size
    expected = vertices.shape[0]
    if expected != len(data):
        raise ValueError('Number of vertices in provided annotation files '
                         'differs from size of vertex-level data array.\n'
                         '    EXPECTED: {} vertices\n'
                         '    RECEIVED: {} vertices'
                         .format(expected, len(data)))

    numerator = np.zeros((n_parc, data.shape[-1]), dtype=data.dtype)
    denominator = np.zeros((n_parc, data.shape[-1]), dtype=data.dtype)
    start = end = 0
    for parc in parcellation:
        labels = load_gifti(parc).agg_data().astype('int')
        indices = np.unique(labels)
        end += len(labels)

        for idx in range(data.shape[-1]):
            currdata = np.squeeze(data[start:end, idx])
            counts, sums = _stats(np.nan_to_num(currdata), labels, indices)
            _, nacounts = _stats(np.isnan(currdata), labels, indices)
            counts = (np.asanyarray(counts, dtype=float)
                      - np.asanyarray(nacounts, dtype=float))

            numerator[indices, idx] += sums
            denominator[indices, idx] += counts

        start = end

    with np.errstate(divide='ignore', invalid='ignore'):
        reduced = np.squeeze(numerator / denominator)[1:]

    return reduced


def spin_data(data, surfaces, parcellation, method='surface', n_rotate=1000,
              spins=None, verbose=False, **kwargs):
    """Project parcellated `data` to `surfaces`, rotate and re-parcellate.

    The data are projected to the vertices with :func:`parcels_to_vertices`,
    resampled by each spin, and averaged back into parcels with
    :func:`vertices_to_parcels`. Re-averaging makes the values differ
    slightly from the originals; a parcel rotated entirely into the
    background is ``nan``.

    Parameters
    ----------
    data
        Parcellated data, ``(P,)``, ordered by label, left hemisphere first.
    surfaces
        Paths to the ``(L, R)`` GIFTI surfaces on which to rotate, usually
        spheres.
    parcellation
        Paths to the ``(L, R)`` GIFTI label files mapping `data` to vertices.
    method
        Checked as in :func:`get_parcel_centroids`, but without effect:
        rotations are generated at the vertices of `surfaces`.
    n_rotate
        Number of rotations.
    spins
        Precomputed vertex spins, an array or a path; generated with
        :func:`gen_spinsamples` if None.
    verbose
        If True, print progress.
    **kwargs
        Passed to :func:`gen_spinsamples`.

    Returns
    -------
    rotated
        Rotated data, ``(P, n_rotate)``.
    cost
        As in :func:`gen_spinsamples`; returned if ``return_cost`` is passed.

    Raises
    ------
    ValueError
        If `parcellation` and the spins differ in vertex count.
    """

    # get coordinates and hemisphere designation for spin generation
    vertices = parcels_to_vertices(data, parcellation)

    if spins is None:
        coords, hemiid = get_parcel_centroids(surfaces, method=method)
        spins = gen_spinsamples(coords, hemiid, n_rotate=n_rotate,
                                verbose=verbose, **kwargs)
        if kwargs.get('return_cost'):
            spins, cost = spins
    spins = load_spins(spins)

    if len(vertices) != len(spins):
        raise ValueError('Provided parcellation files have a different '
                         'number of vertices than the specified surfaces.\n'
                         '    ANNOTATION: {} vertices\n'
                         '     FSAVERAGE: {} vertices'
                         .format(len(vertices), len(spins)))

    spun = np.zeros(data.shape + (n_rotate,))
    for n in range(n_rotate):
        if verbose:
            msg = f'Reducing vertices to parcels: {n:>5}/{n_rotate}'
            print(msg, end='\b' * len(msg), flush=True)
        spun[..., n] = vertices_to_parcels(vertices[spins[:, n]], parcellation)

    if verbose:
        print(' ' * len(msg) + '\b' * len(msg), end='', flush=True)

    if kwargs.get('return_cost'):
        return spun, cost

    return spun

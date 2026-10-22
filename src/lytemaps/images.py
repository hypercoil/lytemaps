# -*- coding: utf-8 -*-
"""Loading, construction and conversion of volume and surface images."""

import gzip
import os
from pathlib import Path
from typing import Iterable

import nibabel as nib
import numpy as np
from nibabel.filebasedimages import ImageFileError
from scipy.interpolate import griddata

PARCIGNORE = [
    'unknown', 'corpuscallosum', 'Background+FreeSurfer_Defined_Medial_Wall',
    '???', 'Unknown', 'Medial_wall', 'Medial wall', 'medial_wall'
]
"""Label names treated as background: unknown and medial-wall labels."""


def construct_surf_gii(vert, tri):
    """Construct a GIFTI surface from the mesh `vert` and `tri`.

    Parameters
    ----------
    vert
        Vertex coordinates, ``(N, 3)``, stored as float32.
    tri
        Triangles as vertex indices, ``(T, 3)``, stored as int32.

    Returns
    -------
    nib.GiftiImage
        The surface, with the coordinate system set to Talairach (code 3).
    """

    vert = nib.gifti.GiftiDataArray(vert, 'NIFTI_INTENT_POINTSET',
                                    'NIFTI_TYPE_FLOAT32',
                                    coordsys=nib.gifti.GiftiCoordSystem(3, 3))
    tri = nib.gifti.GiftiDataArray(tri, 'NIFTI_INTENT_TRIANGLE',
                                   'NIFTI_TYPE_INT32')
    img = nib.GiftiImage(darrays=[vert, tri])

    return img


def construct_shape_gii(data, names=None, intent='NIFTI_INTENT_SHAPE',
                        labels=None):
    """Construct a GIFTI image with one data array per feature of `data`.

    Parameters
    ----------
    data
        Per-vertex data, ``(N,)`` or ``(N, F)``.
    names
        Names of the `F` features, stored as the ``Name`` metadata.
    intent
        NIfTI intent of the arrays: ``'NIFTI_INTENT_SHAPE'`` (stored as
        float32) or ``'NIFTI_INTENT_LABEL'`` (int32); other intents are stored
        as float32.
    labels
        Label names, keyed by their position; used for the label intent only.

    Returns
    -------
    nib.GiftiImage
        The image.

    Raises
    ------
    ValueError
        If `names` does not have `F` entries.
    """

    intent_dtypes = {
        'NIFTI_INTENT_SHAPE': 'float32',
        'NIFTI_INTENT_LABEL': 'int32'
    }
    dtype = intent_dtypes.get(intent, 'float32')

    if data.ndim == 1:
        data = data[:, None]
    if names is not None:
        if len(names) != data.shape[1]:
            raise ValueError('Length of provided `names` does not match '
                             'number of features in `data`')
        names = [{'Name': name} for name in names]
    else:
        names = [{} for _ in range(data.shape[1])]

    labeltable = None
    if labels is not None and intent == 'NIFTI_INTENT_LABEL':
        labeltable = nib.gifti.GiftiLabelTable()
        for key, label in enumerate(labels):
            glabel = nib.gifti.GiftiLabel(key)
            glabel.label = label
            labeltable.labels.append(glabel)

    return nib.GiftiImage(darrays=[
        nib.gifti.GiftiDataArray(darr.astype(dtype), intent=intent,
                                 datatype=f'NIFTI_TYPE_{dtype.upper()}',
                                 meta=meta)
        for darr, meta in zip(data.T, names)
    ], labeltable=labeltable)


def fix_coordsys(fn, val=3):
    """Set the data and transform spaces of the GIFTI file `fn` to `val`.

    The file is overwritten.

    Parameters
    ----------
    fn
        Path to the GIFTI file; the first data array is changed.
    val
        NIfTI xform code (3, Talairach, by default).

    Returns
    -------
    pathlib.Path
        `fn`.
    """

    fn = Path(fn)
    img = nib.load(fn)
    for attr in ('dataspace', 'xformspace'):
        setattr(img.darrays[0].coordsys, attr, val)
    nib.save(img, fn)
    return fn


def load_nifti(img):
    """Load the NIfTI file `img`, or return a ``nib.Nifti1Image`` as is.

    Parameters
    ----------
    img
        Path to a NIfTI file, or a loaded NIfTI image.

    Returns
    -------
    nib.Nifti1Image
        The image.
    """

    try:
        img = nib.load(img)
    except (TypeError) as err:
        if not any([
            isinstance(img, c)
            for c in nib.all_image_classes
            if ('nifti' in repr(c).lower())
        ]):
            raise err
    return img


def load_gifti(img):
    """Load the GIFTI file `img`, or return a ``nib.GiftiImage`` as is.

    A file ending in ``.gii.gz`` is decompressed.

    Parameters
    ----------
    img
        Path to a GIFTI file, or a loaded GIFTI image.

    Returns
    -------
    nib.GiftiImage
        The image.
    """

    try:
        img = nib.load(img)
    except (ImageFileError, TypeError) as err:
        # nibabel cannot load a gzipped GIFTI; decompress it first
        if isinstance(err, ImageFileError) and str(err).endswith('.gii.gz"'):
            with gzip.GzipFile(img) as gz:
                img = nib.GiftiImage.from_bytes(gz.read())
        # it's not a pre-loaded GiftiImage so error out
        elif isinstance(err, TypeError) and (not any([
            isinstance(img, c)
            for c in nib.all_image_classes
            if ('gifti' in repr(c).lower())
        ])):
            raise err

    return img


def load_data(data):
    """Load `data` images (GIFTI or NIfTI) and stack them into an array.

    Parameters
    ----------
    data
        A path or a GIFTI or NIfTI image, or a tuple of them; or an array of
        parcellated data, returned as an array.

    Returns
    -------
    np.ndarray
        The data, squeezed: GIFTI data concatenated along the vertices (the
        hemispheres of a ``(L, R)`` tuple in order), NIfTI data stacked along a
        fourth axis.
    """

    if (isinstance(data, (str, os.PathLike, np.ndarray))
            or not isinstance(data, Iterable)):
        data = (data,)

    try:
        # giimg_like or path_like (gifti)
        out = np.hstack([load_gifti(img).agg_data() for img in data])
    except (AttributeError, TypeError, ValueError, OSError) as err:
        # niimg_like or path_like (nifti)
        if (isinstance(err, AttributeError) or any([
            isinstance(data[0], c)
            for c in nib.all_image_classes
            if ('nifti' in repr(c).lower())
        ])):
            out = np.stack([load_nifti(img).get_fdata() for img in data],
                           axis=3)
        # array_like (parcellated)
        else:
            data = np.asarray(data)
            if data.dtype.name.startswith(('float', 'int')):
                out = np.stack(data, axis=-1)
            else:
                raise err

    return np.squeeze(out)


def obj_to_gifti(obj, fn=None):
    """Convert the CIVET surface file `obj` to a GIFTI surface file.

    Parameters
    ----------
    obj
        Path to the CIVET ``.obj`` file.
    fn
        Output path; `obj` if None. A ``.obj`` suffix becomes ``.surf.gii``.

    Returns
    -------
    pathlib.Path
        Absolute path to the GIFTI file.
    """

    from .civet import read_civet_surf

    img = construct_surf_gii(*read_civet_surf(Path(obj)))
    if fn is None:
        fn = obj
    fn = Path(fn).resolve()
    if fn.name.endswith('.obj'):
        fn = fn.parent / fn.name.replace('.obj', '.surf.gii')
    nib.save(img, fn)

    return fn


def fssurf_to_gifti(surf, fn=None):
    """Convert the FreeSurfer surface file `surf` to a GIFTI surface file.

    Parameters
    ----------
    surf
        Path to the FreeSurfer surface file, as a str.
    fn
        Output path; `surf` with ``.surf.gii`` appended if None.

    Returns
    -------
    pathlib.Path
        Path to the GIFTI file.
    """

    img = construct_surf_gii(*nib.freesurfer.read_geometry(Path(surf)))
    if fn is None:
        fn = surf + '.surf.gii'
    fn = Path(fn)
    nib.save(img, fn)

    return fn


def fsmorph_to_gifti(morph, fn=None, modifier=None):
    """Convert the FreeSurfer morphometry file `morph` to a GIFTI shape file.

    Parameters
    ----------
    morph
        Path to the FreeSurfer morphometry file, as a str.
    fn
        Output path; `morph` with ``.shape.gii`` appended if None.
    modifier
        Factor by which the data are multiplied.

    Returns
    -------
    pathlib.Path
        Path to the GIFTI file.
    """

    data = nib.freesurfer.read_morph_data(Path(morph))
    if modifier is not None:
        data *= float(modifier)
    img = construct_shape_gii(data)
    if fn is None:
        fn = morph + '.shape.gii'
    fn = Path(fn)
    nib.save(img, fn)

    return fn


def interp_surface(data, src, trg, method='nearest'):
    """Interpolate `data` from the `src` surface to the `trg` surface.

    The values are interpolated in 3-D at the vertex coordinates of `trg`
    (:func:`scipy.interpolate.griddata`); the surfaces must be aligned, for
    example as registered spheres.

    Parameters
    ----------
    data
        Path to the GIFTI data on `src`.
    src
        Path to the GIFTI surface of `data`.
    trg
        Path to the GIFTI target surface.
    method
        ``'nearest'`` or ``'linear'``.

    Returns
    -------
    np.ndarray
        `data` at the vertices of `trg`; ``nan`` outside the convex hull of
        `src` for ``'linear'``.

    Raises
    ------
    ValueError
        If `method` is not valid, or `src` and `data` differ in vertex count.
    """

    if method not in ('nearest', 'linear'):
        raise ValueError(f'Provided method {method} invalid')

    src = load_gifti(src).agg_data('NIFTI_INTENT_POINTSET')
    data = load_gifti(data).agg_data()
    if len(src) != len(data):
        raise ValueError('Provided `src` file has different number of '
                         'vertices from `data` file')
    trg = load_gifti(trg).agg_data('NIFTI_INTENT_POINTSET')

    return griddata(src, data, trg, method=method)


def vertex_areas(surface):
    """Compute the area of each vertex of `surface`.

    The area of a vertex is one third of the summed area of its triangles.

    Parameters
    ----------
    surface
        Path to the GIFTI surface.

    Returns
    -------
    np.ndarray
        Vertex areas, ``(N,)``, in the squared units of the coordinates.
    """

    vert, tri = load_gifti(surface).agg_data()
    vectors = np.diff(vert[tri], axis=1)
    cross = np.cross(vectors[:, 0], vectors[:, 1])
    triareas = (np.sqrt(np.sum(cross ** 2, axis=1)) * 0.5) / 3
    areas = np.bincount(tri.flatten(), weights=np.repeat(triareas, 3))

    return areas


def average_surfaces(*surfs):
    """Average the vertex coordinates of the surfaces `surfs`.

    Parameters
    ----------
    *surfs
        Paths to aligned GIFTI surfaces with the same triangles; the triangles
        of the first are used.

    Returns
    -------
    nib.GiftiImage
        The average surface.
    """

    n_surfs = len(surfs)
    vertices = triangles = None
    for surf in surfs:
        img = load_gifti(surf)
        vert = img.agg_data('NIFTI_INTENT_POINTSET')
        if vertices is None:
            vertices = np.zeros_like(vert)
        if triangles is None:
            triangles = img.agg_data('NIFTI_INTENT_TRIANGLE')
        vertices += vert

    vertices /= n_surfs

    return construct_surf_gii(vertices, triangles)


def _relabel(labels, minval=0, bgval=None):
    """Relabel `labels` to consecutive integers from `minval`.

    Parameters
    ----------
    labels
        Labels, ``(N,)``.
    minval
        New value of the smallest label.
    bgval
        If given, the new value of the smallest label instead of `minval`.

    Returns
    -------
    np.ndarray
        The new labels, ``(N,)``, in the order of the old ones.
    """

    labels = np.unique(labels, return_inverse=True)[-1] + minval
    if bgval is not None:
        labels[labels == minval] = bgval
    return labels


def relabel_gifti(parcellation, background=None, offset=None):
    """Relabel GIFTI label images consecutively across hemispheres.

    The background is 0; the labels of the first image become ``1..K``, and
    those of the second continue from ``K + 1``, or from `offset`.

    Parameters
    ----------
    parcellation
        GIFTI label images or paths, ``(L, R)``, or a single one.
    background
        Names of the labels set to 0, the background; :data:`PARCIGNORE` if
        None.
    offset
        Lowest non-background label of the second image.

    Returns
    -------
    tuple of nib.GiftiImage
        The relabelled images.
    """

    relabelled = tuple()
    minval = 0
    if not isinstance(parcellation, tuple):
        parcellation = (parcellation,)

    if background is None:
        background = PARCIGNORE.copy()

    for hemi in parcellation:
        # get necessary info from file
        img = load_gifti(hemi)
        data = img.agg_data().copy()
        labels = img.labeltable.labels
        lt = {v: k for k, v in img.labeltable.get_labels_as_dict().items()}

        # get rid of labels we want to drop
        if background is not None and len(labels) > 0:
            for val in background:
                idx = lt.get(val, 0)
                if idx == 0:
                    continue
                data[data == idx] = 0
                labels = [f for f in labels if f.key != idx]

        # reset labels so they're consecutive and update label keys
        data = _relabel(np.clip(data, 0, None), minval=minval, bgval=0)
        ids = np.unique(data)
        new_labels = []
        if len(labels) > 0:
            for n, i in enumerate(ids):
                lab = labels[n]
                lab.key = i
                new_labels.append(lab)
        minval = len(ids) - 1 if offset is None else int(offset) - 1

        # make new gifti image with updated information
        darr = nib.gifti.GiftiDataArray(data, intent='NIFTI_INTENT_LABEL',
                                        datatype='NIFTI_TYPE_INT32')
        labeltable = nib.gifti.GiftiLabelTable()
        labeltable.labels = new_labels
        img = nib.GiftiImage(darrays=[darr], labeltable=labeltable)
        relabelled += (img,)

    return relabelled


def annot_to_gifti(parcellation, background=None):
    """Convert FreeSurfer annotation files `parcellation` to GIFTI images.

    The labels are then made consecutive across hemispheres with
    :func:`relabel_gifti`.

    Parameters
    ----------
    parcellation
        Path, or tuple of paths, to ``.annot`` files.
    background
        Names of the labels set to 0, the background; :data:`PARCIGNORE` if
        None.

    Returns
    -------
    tuple of nib.GiftiImage
        The GIFTI label images.
    """

    if not isinstance(parcellation, tuple):
        parcellation = (parcellation,)

    gifti = tuple()
    for atlas in parcellation:
        labels, ctab, names = nib.freesurfer.read_annot(atlas)

        darr = nib.gifti.GiftiDataArray(labels, intent='NIFTI_INTENT_LABEL',
                                        datatype='NIFTI_TYPE_INT32')
        labeltable = nib.gifti.GiftiLabelTable()
        for key, label in enumerate(names):
            (r, g, b), a = (ctab[key, :3] / 255), (1.0 if key != 0 else 0.0)
            glabel = nib.gifti.GiftiLabel(key, r, g, b, a)
            glabel.label = label.decode()
            labeltable.labels.append(glabel)

        gifti += (nib.GiftiImage(darrays=[darr], labeltable=labeltable),)

    return relabel_gifti(gifti, background=background)


def dlabel_to_gifti(parcellation):
    """Convert the cortical labels of a CIFTI dlabel file to GIFTI images.

    Parameters
    ----------
    parcellation
        Path to the ``.dlabel.nii`` file.

    Returns
    -------
    tuple of nib.GiftiImage
        Label images of the left and right cortex; vertices not in the CIFTI
        file are 0.
    """

    structures = ('CORTEX_LEFT', 'CORTEX_RIGHT')

    dlabel = nib.load(parcellation)
    parcdata = np.asarray(dlabel.get_fdata(), dtype='int32').squeeze()

    gifti = tuple()
    label_dict = dlabel.header.get_axis(index=0).label[0]
    for bm in dlabel.header.get_index_map(1).brain_models:
        structure = bm.brain_structure
        if structure.startswith('CIFTI_STRUCTURE_'):
            structure = structure[16:]
        if structure not in structures:
            continue
        labels = np.zeros(bm.surface_number_of_vertices, dtype='int32')
        idx = np.asarray(bm.vertex_indices)
        slicer = slice(bm.index_offset, bm.index_offset + bm.index_count)
        labels[idx] = parcdata[slicer]

        darr = nib.gifti.GiftiDataArray(labels, intent='NIFTI_INTENT_LABEL',
                                        datatype='NIFTI_TYPE_INT32')
        labeltable = nib.gifti.GiftiLabelTable()
        for key, (label, (r, g, b, a)) in label_dict.items():
            if key not in labels:
                continue
            glabel = nib.gifti.GiftiLabel(key, r, g, b, a)
            glabel.label = label
            labeltable.labels.append(glabel)
        gifti += (nib.GiftiImage(darrays=[darr], labeltable=labeltable),)

    return gifti


def minc_to_nifti(img, fn=None):
    """Convert MINC `img` to NIfTI format, reoriented to RAS.

    Parameters
    ----------
    img
        Path to the MINC file.
    fn
        Output path; a ``.mnc`` suffix becomes ``.nii.gz``. If None, the image
        is returned and not saved.

    Returns
    -------
    nib.Nifti1Image or pathlib.Path
        The image if `fn` is None, else the absolute path of the saved file.
    """

    mnc = nib.load(img)
    nifti = nib.Nifti1Image(np.asarray(mnc.dataobj), mnc.affine)

    # re-orient nifti image RAS
    orig_ornt = nib.io_orientation(nifti.affine)
    targ_ornt = nib.orientations.axcodes2ornt('RAS')
    transform = nib.orientations.ornt_transform(orig_ornt, targ_ornt)
    nifti = nifti.as_reoriented(transform)

    # save file (if desired)
    if fn is not None:
        fn = Path(fn).resolve()
        if fn.name.endswith('.mnc'):
            fn = fn.parent / fn.name.replace('.mnc', '.nii.gz')
        nib.save(nifti, fn)
        return fn
    return nifti

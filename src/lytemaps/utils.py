# -*- coding: utf-8 -*-
"""Helpers for temporary files, shell commands and random states."""

import numbers
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Optional, Tuple

import numpy as np

Tensor = Any # TODO: This should be the generic array type.


def tmpname(suffix, prefix=None, directory=None):
    """Create an empty temporary file and return its path.

    The caller is responsible for deleting the file.

    Parameters
    ----------
    suffix
        Suffix of the filename.
    prefix
        Prefix of the filename.
    directory
        Directory of the file; the system temporary directory if None.

    Returns
    -------
    pathlib.Path
        Path to the file.
    """

    fd, fn = tempfile.mkstemp(suffix=suffix, prefix=prefix, dir=directory)
    os.close(fd)

    return Path(fn)


def run(cmd, env=None, return_proc=False, quiet=False, **kwargs):
    r"""Run the shell command `cmd`.

    Parameters
    ----------
    cmd
        Command, as a single string.
    env
        Variables added to the current environment for `cmd`.
    return_proc
        If True, return the completed process.
    quiet
        If True, capture stdout and stderr instead of printing them.
    **kwargs
        Passed to :func:`subprocess.run`.

    Returns
    -------
    subprocess.CompletedProcess or None
        The completed process if `return_proc`, else None.

    Raises
    ------
    TypeError
        If `env` is not a dict.
    subprocess.SubprocessError
        If `cmd` exits with a non-zero status; the message includes stderr
        when `quiet`.

    Examples
    --------
    >>> from neuromaps import utils
    >>> p = utils.run('echo "hello world"', return_proc=True, quiet=True)
    >>> p.returncode
    0
    >>> p.stdout  # doctest: +SKIP
    'hello world\n'
    """

    merged_env = os.environ.copy()
    if env is not None:
        if not isinstance(env, dict):
            raise TypeError('Provided `env` must be a dictionary, not {}'
                            .format(type(env)))
        merged_env.update(env)

    opts = dict(check=True, shell=True, universal_newlines=True)
    opts.update(**kwargs)
    if quiet:
        opts.update(dict(stdout=subprocess.PIPE, stderr=subprocess.PIPE))

    try:
        proc = subprocess.run(cmd, env=merged_env, **opts)
    except subprocess.CalledProcessError as err:
        raise subprocess.SubprocessError(
            f'Command failed with non-zero exit status {err.returncode}. '
            f'Error traceback: "{err.stderr.strip()}"'
        )

    if return_proc:
        return proc


def check_fs_subjid(subject_id, subjects_dir=None):
    """Check that `subject_id` exists in the FreeSurfer `subjects_dir`.

    Parameters
    ----------
    subject_id
        FreeSurfer subject ID.
    subjects_dir
        FreeSurfer subjects directory. If None or not a directory,
        ``$SUBJECTS_DIR`` is used, or the current directory if that is unset.

    Returns
    -------
    subject_id
        `subject_id`, unchanged.
    subjects_dir
        Absolute path to the subjects directory used.

    Raises
    ------
    FileNotFoundError
        If ``subjects_dir/subject_id`` is not a directory.
    """

    # check inputs for subjects_dir and subject_id
    if subjects_dir is None or not os.path.isdir(subjects_dir):
        try:
            subjects_dir = os.environ['SUBJECTS_DIR']
        except KeyError:
            subjects_dir = os.getcwd()
    else:
        subjects_dir = os.path.abspath(subjects_dir)

    subjdir = os.path.join(subjects_dir, subject_id)
    if not os.path.isdir(subjdir):
        raise FileNotFoundError('Cannot find specified subject id {} in '
                                'provided subject directory {}.'
                                .format(subject_id, subjects_dir))

    return subject_id, subjects_dir


def get_coor(
    vol: Tensor,
    affine: Tensor,
    mask: Optional[Tensor] = None,
    threshold: float = 0.0,
) -> Tuple[Tensor, Tensor]:
    """Get the values and voxel indices of the voxels of `vol` in a mask.

    Parameters
    ----------
    vol
        Volume data, ``(X, Y, Z)``.
    affine
        Voxel-to-world affine, ``(4, 4)``. Currently unused: the coordinates
        returned are voxel indices, not world coordinates.
    mask
        Boolean mask, ``(X, Y, Z)``. If None, ``vol > threshold``.
    threshold
        Threshold of the default mask.

    Returns
    -------
    values
        Values of the masked voxels, ``(V,)``.
    indices
        Voxel indices of the masked voxels, ``(V, 3)``.
    """
    if mask is None:
        mask = (vol > threshold)
    loc = np.where(mask)

    vol_coor = np.stack(loc)
    return vol[loc], vol_coor.T
    # return vol[loc], (affine @ np.concatenate(
    #     (vol_coor, np.ones((1, vol_coor.shape[-1])))
    # ))[:3].T


def check_random_state(seed):
    """Turn `seed` into a ``np.random.RandomState`` instance.

    Parameters
    ----------
    seed
        ``None`` (or ``np.random``) for the global ``RandomState`` of
        ``np.random``, an int for a new ``RandomState`` seeded with it, or a
        ``RandomState``, which is returned as is.

    Returns
    -------
    np.random.RandomState
        The random state.

    Raises
    ------
    ValueError
        If `seed` is none of these.
    """
    if seed is None or seed is np.random:
        return np.random.mtrand._rand
    if isinstance(seed, numbers.Integral):
        return np.random.RandomState(seed)
    if isinstance(seed, np.random.RandomState):
        return seed
    raise ValueError(
        "%r cannot be used to seed a numpy.random.RandomState instance" % seed
    )

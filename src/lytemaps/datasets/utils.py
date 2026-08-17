# -*- coding: utf-8 -*-
"""
Utilites for loading / creating datasets
"""

import hashlib
import os
import warnings
from typing import Optional

import pooch
import requests


def get_data_dir(data_dir: Optional[str] = None) -> str:
    """
    Gets path to neuromaps data directory

    Parameters
    ----------
    data_dir : str, optional
        Path to use as data directory. If not specified, will check for
        environmental variable 'NEUROMAPS_DATA'; if that is not set, will
        use `~/neuromaps-data` instead. Default: None

    Returns
    -------
    data_dir : str
        Path to use as data directory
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
    """
    Returns `token` if provided or set as environmental variable

    Parameters
    ----------
    token : str, optional
        Personal access token for accessing restricted annotations. Will
        also check the environmental variable 'NEUROMAPS_OSF_TOKEN' if not
        provided; if that is not set no token will be provided and restricted
        annotations will be inaccessible. Default: None

    Returns
    -------
    token : str
        Access token
    """

    if token is None:
        token = os.environ.get('NEUROMAPS_OSF_TOKEN', None)

    return token


def _get_session(token: Optional[str] = None) -> requests.Session:
    """
    Returns requests.Session with `token` auth in header if supplied

    Parameters
    ----------
    token : str, optional
        Personal access token. Will also check the environmental variable
        'NEUROMAPS_OSF_TOKEN' if not provided. Default: None

    Returns
    -------
    session : requests.Session
        Session instance with authentication in header
    """

    session = requests.Session()
    token = _get_token(token)
    if token is not None:
        session.headers['Authorization'] = 'Bearer {}'.format(token)

    return session


def _md5_sum_file(path: str) -> str:
    """
    Stolen from nilearn.
    Calculates the MD5 sum of a file.
    """
    with open(path, 'rb') as f:
        m = hashlib.md5()
        while True:
            data = f.read(8192)
            if not data:
                break
            m.update(data)
    return m.hexdigest()


def _sha256_sum_file(path: str) -> str:
    """
    Calculates the SHA-256 sum of a file.

    The forward-primary hash for the mirror registry (D5 dual-hash);
    the ``pooch`` cache verifies fetched files against it.
    """
    with open(path, 'rb') as f:
        m = hashlib.sha256()
        while True:
            data = f.read(8192)
            if not data:
                break
            m.update(data)
    return m.hexdigest()


class Bunch(dict):
    """
    Stolen from sklearn.utils.Bunch
    """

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

# -*- coding: utf-8 -*-
"""Surrogate brain maps with matched spatial autocorrelation (Burt 2018).

The map is modelled as a spatial autoregressive process,
``y = rho * W @ y + u``, with weights ``W`` that decay as ``exp(-d / d0)``
with the distance ``d``. A surrogate solves
``(I - rho * W) s = u`` for Gaussian noise ``u`` and takes the values of
`y` in the rank order of ``s``.
"""

import warnings

import numpy as np
from scipy import sparse as ssp
from scipy.optimize import least_squares
from scipy.stats import boxcox


def _make_weight_matrix(x, d0):
    """Construct the weight matrix ``exp(-x / d0)``, zero on the diagonal.

    Parameters
    ----------
    x
        Distance matrix, ``(N, N)``.
    d0
        Spatial scale of the autocorrelation, in the units of `x`.

    Returns
    -------
    np.ndarray
        Weights, ``(N, N)``, each column divided by the sum of the matching
        row.
    """

    with np.errstate(over='ignore'):
        weight = np.exp(-x / d0) * np.logical_not(np.eye(len(x), dtype=bool))

    with np.errstate(invalid='ignore'):
        return weight / np.sum(weight, axis=1)


def estimate_rho_d0(x, y, rho=None, d0=None):
    """Estimate `rho` and `d0` by a least-squares fit to `y`.

    `y` is Box-Cox transformed and centred, and the residual
    ``y - rho * W(d0) @ y`` is minimised by Levenberg-Marquardt.

    Parameters
    ----------
    x
        Distance matrix, ``(N, N)``.
    y
        Brain map, ``(N,)``; all values must be positive for the Box-Cox
        transform.
    rho
        Initial value of `rho`; 1.0 if None.
    d0
        Initial value of `d0`; 1.0 if None.

    Returns
    -------
    np.ndarray
        The estimates ``[rho, d0]``.
    """

    def _estimate(parameters, x, y):
        rho, d0 = parameters
        y_hat = rho * (_make_weight_matrix(x, d0) @ y)
        return y - y_hat

    if rho is None:
        rho = 1.0
    if d0 is None:
        d0 = 1.0

    y, *_ = boxcox(y)
    y -= y.mean()

    return least_squares(_estimate, [rho, d0], args=(x, y), method='lm').x


def make_surrogate(x, y, rho=None, d0=None, seed=None, return_order=False,
                   return_params=False):
    """Generate a surrogate map of `y` with its spatial autocorrelation.

    Parameters
    ----------
    x
        Distance matrix, ``(N, N)``.
    y
        Brain map, ``(N,)``; all values must be positive if `rho` or `d0` is
        estimated.
    rho, d0
        Model parameters; both are estimated with :func:`estimate_rho_d0` if
        either is None.
    seed
        Seed of ``np.random.default_rng``.
    return_order
        If True, also return the rank order.
    return_params
        If True, also return ``(rho, d0)``.

    Returns
    -------
    surrogate
        The values of `y` permuted into the surrogate's rank order, ``(N,)``.
    order
        Indices that sort the surrogate before the values of `y` are
        assigned; returned if `return_order`.
    params
        ``(rho, d0)``; returned if `return_params`.
    """

    rs = np.random.default_rng(seed)

    if rho is None or d0 is None:
        rho, d0 = estimate_rho_d0(x, y, rho=rho, d0=d0)

    w = _make_weight_matrix(x, d0)
    u = rs.standard_normal(len(x))
    i = np.identity(len(x))
    surr = np.linalg.solve(i - rho * w, u)

    order = surr.argsort()
    surr[order] = np.sort(y)

    out = (surr,)

    if return_order:
        out += (order,)
    if return_params:
        out += ((rho, d0),)

    return out[0] if len(out) == 1 else out


def batch_surrogates(x, y, rho=None, d0=None, seed=None, n_surr=1000,
                     n_jobs=1):
    """Generate `n_surr` surrogate maps of `y` by the Burt 2018 method.

    Parameters
    ----------
    x
        Distance matrix, ``(N, N)``.
    y
        Brain map, ``(N,)``; all values must be positive if `rho` or `d0` is
        estimated.
    rho, d0
        Model parameters; both are estimated with :func:`estimate_rho_d0` if
        either is None.
    seed
        Seed of ``np.random.default_rng``, from which each surrogate's seed is
        drawn.
    n_surr
        Number of surrogates.
    n_jobs
        Number of parallel jobs (``joblib``). If more than half the entries of
        ``I - rho * W`` are near zero, a sparse solver is used.

    Returns
    -------
    np.ndarray
        Surrogates, ``(N, n_surr)``.

    Warns
    -----
    UserWarning
        If `n_jobs` is not 1 and joblib is not installed.
    """

    try:
        from joblib import Parallel, delayed
        joblib_avail = True
    except ImportError:
        if n_jobs != 1:
            warnings.warn('joblib not available; cannot parallelize')
        joblib_avail = False

    def _quick_surr(iw, ysort, seed=None):
        rs = np.random.default_rng(seed)
        u = rs.standard_normal(iw.shape[0])
        if ssp.issparse(iw):
            surr = ssp.linalg.spsolve(iw, u)
        else:
            surr = np.linalg.solve(iw, u)
        surr[surr.argsort()] = ysort

        return surr

    rs = np.random.default_rng(seed)
    seeds = rs.integers(np.iinfo(np.int32).max, size=n_surr)

    if rho is None or d0 is None:
        rho, d0 = estimate_rho_d0(x, y)
    iw = np.identity(len(x)) - rho * _make_weight_matrix(x, d0)
    zeros = np.isclose(iw, 0)
    if (zeros.sum() / iw.size) > 0.5:
        iw[np.isclose(iw, 0)] = 0
        iw = ssp.csr_matrix(iw)
    ysort = np.sort(y)

    if joblib_avail:
        surrs = Parallel(n_jobs=n_jobs)(
            delayed(_quick_surr)(iw, ysort, seed=seed) for seed in seeds
        )
    else:
        surrs = [_quick_surr(iw, ysort, seed=seed) for seed in seeds]

    return np.column_stack(surrs)

# -*- coding: utf-8 -*-
"""Spatial correlation of brain maps and permutation tests."""

from functools import partial

import numpy as np
from scipy import special
from scipy import stats as sstats

from .images import load_data
from .utils import check_random_state


def _chk2_asarray(a, b, axis):
    # Inlined from scipy.stats._stats_py (private API in scipy <
    # 1.16). Vendored here to keep lytemaps decoupled from scipy
    # internals, which have moved/disappeared over scipy releases.
    # Empty-input policy: pass through unchanged. ``efficient_pearsonr``
    # handles empty arrays explicitly downstream (NaN return),
    # matching the pre-scipy-1.16 behaviour callers depend on.
    if axis is None:
        a = np.ravel(a)
        b = np.ravel(b)
        outaxis = 0
    else:
        a = np.asarray(a)
        b = np.asarray(b)
        outaxis = axis
    return a, b, outaxis


def compare_images(src, trg, metric='pearsonr', ignore_zero=True, nulls=None,
                   nan_policy='omit', return_nulls=False):
    """Compute the similarity of the maps `src` and `trg`.

    Maps of two hemispheres are concatenated before comparison.

    Parameters
    ----------
    src, trg
        Maps: paths, ``nib.Nifti1Image`` or ``nib.GiftiImage``, ``(L, R)``
        tuples of them, or arrays of parcellated data.
    metric
        ``'pearsonr'``, ``'spearmanr'``, or a callable that takes two arrays
        and returns a float.
    ignore_zero
        If True, entries that are zero in either map are excluded.
    nulls
        Null maps of `src`, ``(N, P)``, for a non-parametric p-value (see
        :func:`permtest_metric`). If None, no p-value is computed.
    nan_policy
        ``'omit'`` excludes entries that are ``nan`` in either map,
        ``'raise'`` raises ``ValueError``, ``'propagate'`` keeps them.
    return_nulls
        If True, also return the null distribution; requires `nulls`.

    Returns
    -------
    similarity
        Similarity of `src` and `trg`.
    pvalue
        Two-tailed non-parametric p-value; returned if `nulls` is given.
    nulls
        Similarities of the null maps with `trg`, ``(P,)``; returned if
        `return_nulls`.

    Raises
    ------
    ValueError
        If `metric` is not valid, or `return_nulls` is True without `nulls`.
    """

    methods = ('pearsonr', 'spearmanr')
    if metric not in methods:
        if not callable(metric):
            raise ValueError(f'Invalid `metric`: {metric}')
        else:
            if not isinstance(metric([1, 1], [1, 1]), float):
                raise ValueError('Provided callable `metric` must accept two '
                                 'inputs and return single value.')

    if return_nulls and nulls is None:
        raise ValueError('`return_nulls` cannot be True when `nulls` is None.')

    srcdata, trgdata = load_data(src), load_data(trg)

    # drop NaNs (if nan_policy==`omit`) and zeros (if ignore_zero=True)
    zeromask = np.zeros(len(srcdata), dtype=bool)
    if ignore_zero:
        zeromask = np.logical_or(np.isclose(srcdata, 0),
                                 np.isclose(trgdata, 0))
    nanmask = np.logical_or(np.isnan(srcdata), np.isnan(trgdata))
    if nan_policy == 'raise':
        if np.any(nanmask):
            raise ValueError('Inputs contain nan')
    elif nan_policy == 'omit':
        mask = np.logical_and(np.logical_not(zeromask),
                              np.logical_not(nanmask))
    elif nan_policy == 'propagate':
        mask = np.logical_not(zeromask)
    srcdata, trgdata = srcdata[mask], trgdata[mask]

    if metric in methods:
        if metric == 'spearmanr':
            srcdata = sstats.rankdata(srcdata)
            trgdata = sstats.rankdata(trgdata)
        metric = partial(efficient_pearsonr, return_pval=False)

    if nulls is not None:
        n_perm = nulls.shape[-1]
        nulls = nulls[mask]
        return permtest_metric(srcdata, trgdata, metric, n_perm=n_perm,
                               nulls=nulls, nan_policy=nan_policy,
                               return_nulls=return_nulls)

    return metric(srcdata, trgdata)


def permtest_metric(a, b, metric='pearsonr', n_perm=1000, seed=0, nulls=None,
                    nan_policy='propagate', return_nulls=False):
    """Compute a non-parametric p-value of `metric` between `a` and `b`.

    The p-value is two-tailed: the fraction of the `n_perm` permutations of
    `a`, or of the null arrays `nulls`, whose absolute similarity with `b`
    is at least that of `a`, counting `a` itself. The smallest p-value is
    therefore ``1 / (n_perm + 1)``.

    Parameters
    ----------
    a, b
        Samples of equal length, ``(N,)``.
    metric
        ``'pearsonr'``, ``'spearmanr'``, or a callable that takes two arrays
        and returns a float.
    n_perm
        Number of random permutations of `a`.
    seed
        ``None``, an int or a ``np.random.RandomState``.
    nulls
        Null arrays, ``(N, P)``, used in place of permutations of `a`; then
        ``n_perm = P``.
    nan_policy
        ``'propagate'`` returns ``nan`` if an input contains ``nan``,
        ``'raise'`` raises ``ValueError``, ``'omit'`` ignores the ``nan``
        entries.
    return_nulls
        If True, also return the null distribution.

    Returns
    -------
    similarity
        Similarity of `a` and `b`.
    pvalue
        Two-tailed non-parametric p-value.
    nulls
        Null similarities, ``(n_perm,)``; returned if `return_nulls`.

    Raises
    ------
    ValueError
        If `a` and `b` differ in length, or they contain ``nan`` and
        `nan_policy` is ``'raise'``.
    """

    def nan_wrap(a, b, nan_policy='propagate'):
        nanmask = np.logical_or(np.isnan(a), np.isnan(b))
        if nan_policy == 'raise':
            if np.any(nanmask):
                raise ValueError('Input contains nan')
        elif nan_policy == 'omit':
            a, b = a[~nanmask], b[~nanmask]
        return metric(a, b)

    a, b, _ = _chk2_asarray(a, b, 0)
    rs = check_random_state(seed)

    if len(a) != len(b):
        raise ValueError('Provided arrays do not have same length')

    if a.size == 0 or b.size == 0:
        return np.nan, np.nan

    methods = ('pearsonr', 'spearmanr')
    if metric in methods:
        if metric == 'spearmanr':
            a, b = sstats.rankdata(a), sstats.rankdata(b)
        compfunc = partial(efficient_pearsonr, return_pval=False)
    else:
        compfunc = nan_wrap

    if nulls is not None:
        n_perm = nulls.shape[-1]

    # divide by one forces coercion to float if ndim = 0
    true_sim = compfunc(a, b, nan_policy=nan_policy) / 1
    abs_true = np.abs(true_sim)

    permutations = np.ones(true_sim.shape)
    nulldist = np.zeros(((n_perm, ) + true_sim.shape))
    for perm in range(n_perm):
        # permute `a` and determine whether correlations exceed original
        ap = a[rs.permutation(len(a))] if nulls is None else nulls[:, perm]
        nullcomp = compfunc(ap, b, nan_policy=nan_policy)
        permutations += np.abs(nullcomp) >= abs_true
        nulldist[perm] = nullcomp

    pvals = permutations / (n_perm + 1)  # + 1 in denom accounts for true_sim

    if return_nulls:
        return true_sim, pvals, nulldist

    return true_sim, pvals


def efficient_pearsonr(a, b, ddof=1, nan_policy='propagate', return_pval=True):
    """Compute the Pearson correlation of the matching columns of `a` and `b`.

    Empty inputs return ``(nan, nan)``.

    Parameters
    ----------
    a, b
        Samples, ``(N,)`` or ``(N, K)``, of equal length; the columns
        broadcast if their numbers differ.
    ddof
        Delta degrees of freedom of the standard deviations.
    nan_policy
        ``'propagate'`` returns ``nan`` if an input contains ``nan``,
        ``'raise'`` raises ``ValueError``, ``'omit'`` ignores the ``nan``
        entries. With ``'omit'``, an entry that is ``nan`` in either input is
        excluded from both.
    return_pval
        If True, also return the p-values.

    Returns
    -------
    corr
        Correlation of each column pair, a float or ``(K,)``.
    pval
        Two-tailed parametric p-values, as for :func:`scipy.stats.pearsonr`;
        returned if `return_pval`.

    Raises
    ------
    ValueError
        If `a` and `b` differ in length, `nan_policy` is not valid, or they
        contain ``nan`` and `nan_policy` is ``'raise'``.
    """

    a, b, axis = _chk2_asarray(a, b, 0)
    if len(a) != len(b):
        raise ValueError('Provided arrays do not have same length')

    if a.size == 0 or b.size == 0:
        return np.nan, np.nan

    if nan_policy not in ('propagate', 'raise', 'omit'):
        raise ValueError(f'Value for nan_policy "{nan_policy}" not allowed')

    a, b = a.reshape(len(a), -1), b.reshape(len(b), -1)
    if (a.shape[1] != b.shape[1]):
        a, b = np.broadcast_arrays(a, b)

    mask = np.logical_or(np.isnan(a), np.isnan(b))
    if nan_policy == 'raise' and np.any(mask):
        raise ValueError('Input contains nan')
    elif nan_policy == 'omit':
        # avoid making copies of the data, if possible
        a = np.ma.masked_array(a, mask, copy=False, fill_value=np.nan)
        b = np.ma.masked_array(b, mask, copy=False, fill_value=np.nan)

    with np.errstate(invalid='ignore'):
        corr = (sstats.zscore(a, ddof=ddof, nan_policy=nan_policy)
                * sstats.zscore(b, ddof=ddof, nan_policy=nan_policy))

    sumfunc, n_obs = np.sum, len(a)
    if nan_policy == 'omit':
        corr = corr.filled(np.nan)
        sumfunc = np.nansum
        n_obs = np.squeeze(np.sum(np.logical_not(np.isnan(corr)), axis=0))

    corr = sumfunc(corr, axis=0) / (n_obs - 1)
    corr = np.squeeze(np.clip(corr, -1, 1)) / 1

    if return_pval:
        # as in scipy.stats.pearsonr; ``betainc`` is the regularised
        # incomplete beta function
        ab = (n_obs / 2) - 1
        prob = 2 * special.betainc(ab, ab, 0.5 * (1 - np.abs(corr)))

        return corr, prob

    return corr

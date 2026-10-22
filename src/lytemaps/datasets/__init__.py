"""Fetchers for templates, atlases and annotations.

The package exposes two interfaces:

* **neuromaps-compatible fetchers**: :func:`fetch_fsaverage`,
  :func:`fetch_fslr`, :func:`fetch_civet`, :func:`fetch_mni152`,
  :func:`fetch_regfusion`, :func:`fetch_all_atlases`,
  :func:`fetch_annotation`, :func:`available_annotations` and
  :func:`available_tags`. These keep the call signatures of neuromaps.
* **templateflow-first fetchers**: :func:`fetch_template`,
  :func:`fetch_surface`, :func:`fetch_transform`,
  :func:`fetch_atlas_keyword`, :func:`available_templates`,
  :func:`available_atlases`, :func:`template_description` and
  :func:`template_citations`. These route through
  :func:`lytemaps.datasets.fetch.fetch`, which prefers templateflow when
  templateflow indexes the requested resource.

:func:`fetch_atlas` dispatches between the two by call shape: with a
``template`` keyword it calls :func:`fetch_atlas_keyword`; with positional
arguments, ``fetch_atlas('fsLR', '32k')``, it calls the neuromaps-compatible
fetcher and warns with ``DeprecationWarning``.
"""
from __future__ import annotations

import warnings
from typing import Any

from .annotations import (  # noqa: F401
    available_annotations,
    available_tags,
    fetch_annotation,
)
from .atlases import (  # noqa: F401
    ALIAS,
    DENSITIES,
    fetch_all_atlases,
    fetch_bmex,
    fetch_civet,
    fetch_fsaverage,
    fetch_fslr,
    fetch_lifespan_strip,
    fetch_lifespan_strip_histref,
    fetch_mni152,
    fetch_regfusion,
    get_atlas_dir,
)
from .atlases import fetch_atlas as _legacy_fetch_atlas
from .contributions import upload_annotation  # noqa: F401
from .fetch import (  # noqa: F401
    available_atlases,
    available_templates,
    fetch_atlas_keyword,
    fetch_surface,
    fetch_template,
    fetch_transform,
    template_citations,
    template_description,
)


def fetch_atlas(*args: Any, **kwargs: Any) -> Any:
    """Fetch an atlas by the neuromaps-compatible or the keyword call shape.

    The call shape is chosen by the ``template`` keyword:

    1. With ``template``, ``fetch_atlas(template=..., atlas=..., ...)``
       calls :func:`fetch_atlas_keyword` with the same keywords.
    2. Without ``template``, ``fetch_atlas(atlas, density, ...)`` calls
       the neuromaps-compatible :func:`lytemaps.datasets.atlases.fetch_atlas`,
       where ``atlas`` is one of ``'civet'``, ``'fsaverage'``, ``'fsLR'``
       and ``'MNI152'``. This form is deprecated and warns with
       ``DeprecationWarning``.

    Parameters
    ----------
    *args
        Positional arguments of the neuromaps-compatible form.
    **kwargs
        Keyword arguments of either form.

    Returns
    -------
    Any
        The return of the fetcher called.

    Raises
    ------
    TypeError
        If neither positional arguments nor an ``atlas`` or ``template``
        keyword is given.
    """
    if "template" in kwargs:
        return fetch_atlas_keyword(**kwargs)
    if args or "atlas" in kwargs:
        warnings.warn(
            "fetch_atlas(atlas, density) is the legacy "
            "neuromaps-compatible form. Use "
            "fetch_template(template=..., suffix=...) for "
            "surface templates, or fetch_atlas(template=..., "
            "atlas=...) for parcellations.",
            DeprecationWarning,
            stacklevel=2,
        )
        return _legacy_fetch_atlas(*args, **kwargs)
    raise TypeError(
        "fetch_atlas() requires either the legacy positional "
        "form fetch_atlas(atlas, density) or the new keyword "
        "form fetch_atlas(template=..., atlas=...)."
    )


__all__ = [
    # Legacy neuromaps-compatible
    "ALIAS",
    "DENSITIES",
    "available_annotations",
    "available_tags",
    "fetch_all_atlases",
    "fetch_annotation",
    "fetch_atlas",
    "fetch_bmex",
    "fetch_civet",
    "fetch_fsaverage",
    "fetch_fslr",
    "fetch_lifespan_strip",
    "fetch_lifespan_strip_histref",
    "fetch_mni152",
    "fetch_regfusion",
    "get_atlas_dir",
    "upload_annotation",
    # New templateflow-first surface
    "available_atlases",
    "available_templates",
    "fetch_atlas_keyword",
    "fetch_surface",
    "fetch_template",
    "fetch_transform",
    "template_citations",
    "template_description",
]

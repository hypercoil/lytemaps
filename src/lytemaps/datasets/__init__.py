"""Lytemaps datasets -- fetchers for templates, atlases, annotations.

Two surfaces live here:

* **Legacy neuromaps-compatible** -- ``fetch_fsaverage``,
  ``fetch_fslr``, ``fetch_civet``, ``fetch_mni152``,
  ``fetch_atlas`` (positional), ``fetch_annotation``, etc.
  Preserved verbatim for back-compat with code pinned to
  neuromaps's call shape.

* **Templateflow-first unified surface** (new in v0.1) --
  ``fetch_template``, ``fetch_surface``, ``fetch_transform``,
  ``fetch_atlas`` (keyword form), ``available_templates``,
  ``available_atlases``, ``template_description``,
  ``template_citations``. These route through the unified
  fetcher in :mod:`lytemaps.datasets.fetch` and prefer
  templateflow when it indexes the requested resource.

``fetch_atlas`` is the one name that means two things; it
dispatches by call shape -- positional ``fetch_atlas('fsLR',
'32k')`` routes to the legacy surface (with
``DeprecationWarning``); keyword ``fetch_atlas(template='fsLR',
atlas='Schaefer2018')`` routes to the new templateflow path.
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
    fetch_civet,
    fetch_fsaverage,
    fetch_fslr,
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
    """Dispatch between the legacy positional shape and the new
    keyword-driven templateflow path.

    Two supported call shapes:

    1. **Legacy (neuromaps-compatible).** Positional
       ``fetch_atlas(atlas, density, ...)`` where ``atlas`` is
       one of the four historical surface templates
       (``civet``/``fsaverage``/``fsLR``/``MNI152``). Emits a
       ``DeprecationWarning`` recommending ``fetch_template``.
    2. **New (templateflow keyword form).** ``fetch_atlas(
       template=..., atlas=..., scale=..., segmentation=...,
       ...)``. Routes through the unified fetcher.

    The disambiguator: presence of the ``template`` keyword
    argument. If absent, treat as the legacy call. If present,
    treat as the keyword form.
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
    "fetch_civet",
    "fetch_fsaverage",
    "fetch_fslr",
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

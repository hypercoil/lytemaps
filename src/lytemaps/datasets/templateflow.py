"""TemplateFlow backend of the unified fetcher.

Canonical queries (:mod:`lytemaps.entities`) are translated into
templateflow keyword arguments. The templateflow client ships a skeleton
of zero-byte placeholder files:

- :func:`try_match` matches a query against the skeleton, offline.
- :func:`fetch` downloads the matching files from templateflow's S3 store
  and returns their paths.

All access to ``templateflow.api`` in lytemaps goes through this module.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping


@dataclass(frozen=True)
class MatchResult:
    """Result of an offline match of a query against templateflow."""

    found: bool = False
    """True if at least one file of templateflow's skeleton matches."""
    paths: tuple[Path, ...] = field(default_factory=tuple)
    """Matching paths on disk; zero-byte placeholders until :func:`fetch`
    downloads them."""


# ---------------------------------------------------------------------------
# Lazy import wrapper
# ---------------------------------------------------------------------------
#
# ``import templateflow.api`` triggers skel extraction on first
# call (if $TEMPLATEFLOW_HOME is empty). We defer the import to
# the first call to ``try_match`` / ``fetch`` so ``import
# lytemaps`` stays fast and side-effect-free.


def _api():
    """Import and return ``templateflow.api`` lazily."""
    from templateflow import api  # type: ignore[import-not-found]
    return api


# ---------------------------------------------------------------------------
# Entity translation
# ---------------------------------------------------------------------------
#
# Most lytemaps canonical entities have matching templateflow
# keyword names -- but a few don't. ``space`` is a separate
# templateflow entity (it can co-exist with ``template``);
# annotation/neuromaps-only entities (``source``, ``tags``) are
# stripped because templateflow doesn't index them.


_LYTEMAPS_TO_TF: Mapping[str, str] = {
    "template": "template",
    "atlas": "atlas",
    "cohort": "cohort",
    "density": "density",
    "resolution": "resolution",
    "hemi": "hemi",
    "desc": "desc",
    "suffix": "suffix",
    "extension": "extension",
    "label": "label",
    "scale": "scale",
    "segmentation": "segmentation",
    "space": "space",
    # Transform entities -- templateflow uses ``from`` / ``to``,
    # but the keyword args accept underscore-prefixed names too.
    # We translate to the unambiguous keyword names that pyBIDS
    # accepts. ``from`` is a Python reserved word so the
    # underlying call uses ``**kwargs`` to thread it through.
    "from_template": "from",
    "to_template": "to",
    "mode": "mode",
}

# Entities that templateflow doesn't know about at all. We
# silently drop them from the templateflow call (the unified
# fetcher decides which backend handles them).
_LYTEMAPS_ONLY = frozenset({"source", "tags"})


def to_templateflow_kwargs(query: Mapping[str, Any]) -> dict[str, Any]:
    """Translate a canonicalised query into templateflow keyword arguments.

    The keywords are those of ``templateflow.api.ls`` and
    ``templateflow.api.get``. Entities that templateflow does not index
    (``source``, ``tags``) are dropped. The filenames of templateflow
    transforms encode no ``to-`` entity, the target template being the
    directory ``tpl-<target>/``; when both ``template`` and ``to_template``
    are present, ``to_template`` is dropped because templateflow cannot match
    on it.

    Parameters
    ----------
    query
        Query canonicalised by :func:`lytemaps.entities.normalise`.

    Returns
    -------
    dict[str, Any]
        Keyword arguments, with ``template`` as a keyword.
    """
    out: dict[str, Any] = {}
    has_template = "template" in query
    for key, value in query.items():
        if key in _LYTEMAPS_ONLY:
            continue
        # Drop ``to_template`` when ``template`` is already
        # supplied -- templateflow's xfm filenames don't encode
        # a ``to-`` entity (it's implicit in the parent dir).
        if key == "to_template" and has_template:
            continue
        tf_key = _LYTEMAPS_TO_TF.get(key)
        if tf_key is None:
            # An entity templateflow doesn't recognise. Skip
            # silently -- the unified fetcher's templateflow path
            # is offered first; if templateflow can't match, the
            # fetcher falls back to OSF.
            continue
        out[tf_key] = value
    return out


# ---------------------------------------------------------------------------
# Public adapter API
# ---------------------------------------------------------------------------


def try_match(query: Mapping[str, Any]) -> MatchResult:
    """Match `query` against templateflow's local skeleton, offline.

    A query with an entity that templateflow does not index (``source``,
    ``tags``), an empty query, and a query that templateflow fails to
    evaluate (such as one naming an unknown template) match nothing.

    Parameters
    ----------
    query
        Query canonicalised by :func:`lytemaps.entities.normalise`.

    Returns
    -------
    MatchResult
        The matching paths, zero-byte placeholders until :func:`fetch`
        downloads them.
    """
    if any(k in _LYTEMAPS_ONLY for k in query):
        return MatchResult(found=False)
    tf_kwargs = to_templateflow_kwargs(query)
    if not tf_kwargs:
        # An empty query would match every file in templateflow,
        # which is never what the caller wants.
        return MatchResult(found=False)
    api = _api()
    try:
        paths = api.ls(**tf_kwargs)
    except Exception:
        # pyBIDS occasionally raises when given an unknown
        # template name. Treat as a no-match -- let the next
        # backend in the chain handle it.
        return MatchResult(found=False)
    if not paths:
        return MatchResult(found=False)
    return MatchResult(
        found=True,
        paths=tuple(Path(p) for p in paths),
    )


def fetch(query: Mapping[str, Any]) -> list[Path]:
    """Resolve `query` with templateflow, downloading any missing files.

    Parameters
    ----------
    query
        Query canonicalised by :func:`lytemaps.entities.normalise`.

    Returns
    -------
    list of pathlib.Path
        Paths to the matching files; a list even for a single file.

    Raises
    ------
    FileNotFoundError
        If no entity of `query` is indexed by templateflow.
    Exception
        Raised by templateflow if no file matches.
    """
    tf_kwargs = to_templateflow_kwargs(query)
    if not tf_kwargs:
        raise FileNotFoundError(
            f"Empty templateflow query (after entity translation): "
            f"{dict(query)}"
        )
    api = _api()
    result = api.get(**tf_kwargs, raise_empty=True)
    if isinstance(result, list):
        return [Path(p) for p in result]
    return [Path(result)]


def get_metadata(template: str) -> dict[str, Any]:
    """Return the parsed ``template_description.json`` of `template`.

    Parameters
    ----------
    template
        Templateflow template identifier.

    Returns
    -------
    dict[str, Any]
        The template description.
    """
    api = _api()
    return dict(api.get_metadata(template))


_SPECIES_ALIASES: Mapping[str, tuple[str, ...]] = {
    # Common name -> substrings that should match in the
    # descriptor's ``Species`` field (case-insensitive).
    "human":     ("homo sapiens", "human"),
    "macaque":   ("macaca", "macaque", "rhesus"),
    "marmoset":  ("callithrix", "marmoset"),
    "rat":       ("rattus", "rat"),
    "mouse":     ("mus musculus", "mouse"),
}


def available_templates(species: str | None = None) -> list[str]:
    """List the templates templateflow indexes, sorted.

    Parameters
    ----------
    species
        If given, keep the templates whose ``Species`` description contains
        it, case-insensitively. The common names ``'human'``, ``'macaque'``,
        ``'marmoset'``, ``'rat'`` and ``'mouse'`` also match the scientific
        names.

    Returns
    -------
    list of str
        Template identifiers.
    """
    api = _api()
    names: list[str] = sorted(api.templates())
    if species is None:
        return names
    target = species.lower().strip()
    needles = _SPECIES_ALIASES.get(target, (target,))
    out: list[str] = []
    for name in names:
        try:
            descriptor = api.get_metadata(name)
        except Exception:
            continue
        descriptor_species = str(
            descriptor.get("Species", "")
        ).lower()
        if any(n in descriptor_species for n in needles):
            out.append(name)
    return out


def available_atlases(template: str | None = None) -> list[str]:
    """List the atlases templateflow indexes.

    Parameters
    ----------
    template
        If given, list the atlases of this template only.

    Returns
    -------
    list of str
        Atlas names.
    """
    api = _api()
    if template is not None:
        atlases = api.TF_LAYOUT.get_atlases(template=template)
    else:
        atlases = api.TF_LAYOUT.get_atlases()
    # pyBIDS returns a sorted list of unique strings.
    return [a for a in atlases if a]


__all__ = [
    "MatchResult",
    "available_atlases",
    "available_templates",
    "fetch",
    "get_metadata",
    "to_templateflow_kwargs",
    "try_match",
]

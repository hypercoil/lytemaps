"""TemplateFlow adapter for lytemaps queries.

This module is the *only* place lytemaps touches the
``templateflow.api`` surface. It translates canonical lytemaps
entity queries (via :mod:`lytemaps.entities`) into templateflow's
keyword surface, runs the query against templateflow's offline
skel (for existence checks) or its S3 backend (for actual
downloads), and reshapes the result into a uniform list-of-Paths.

The templateflow client itself ships a zero-byte skel that lets
us answer "does templateflow have this resource?" without
network traffic; ``try_match`` exploits that. Only ``fetch``
triggers real downloads.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping


@dataclass(frozen=True)
class MatchResult:
    """The result of asking the backend "do you have this?".

    Attributes
    ----------
    found : bool
        True if at least one file in templateflow's skel matches
        the query.
    paths : tuple[Path, ...]
        The matching paths, drawn from the skel. These are
        always real paths on disk (the skel makes them zero-byte
        placeholders until ``fetch`` triggers the real download).
    """

    found: bool = False
    paths: tuple[Path, ...] = field(default_factory=tuple)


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
    """Translate a canonicalised lytemaps query into the
    keyword-argument dict that ``templateflow.api.ls`` /
    ``templateflow.api.get`` accept.

    Lytemaps entities templateflow doesn't index
    (``source``, ``tags``) are dropped.

    Transform queries: templateflow xfm files don't carry a
    ``to-`` entity in their filenames (the target template is
    implicit via the directory ``tpl-<target>/``). When both
    ``template`` and ``to_template`` are present, this function
    drops ``to_template`` since the templateflow index has no
    column to match it against.

    Parameters
    ----------
    query : Mapping[str, Any]
        A query already canonicalised by
        :func:`lytemaps.entities.normalise`.

    Returns
    -------
    dict[str, Any]
        The kwargs to pass to ``templateflow.api.get`` /
        ``templateflow.api.ls``. The ``template`` value is
        carried under its own key (not as a positional argument).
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
    """Ask templateflow "do you have files matching this?" offline.

    Uses ``templateflow.api.ls`` against the lazy skel. No
    network traffic. Returns a :class:`MatchResult` with the
    matching paths (zero-byte placeholders until fetched).

    If the query mentions any lytemaps-only entity
    (``source``, ``tags``) we skip templateflow entirely --
    the templateflow corpus doesn't carry that information
    so any match would be coincidental.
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
    """Resolve a templateflow query, downloading any missing
    bytes via templateflow's S3 backend.

    The returned list is always a list, even when a single file
    matches. The unified fetcher collapses to a single Path at
    the public surface when appropriate.

    Raises
    ------
    FileNotFoundError
        If templateflow's index has no match for the query.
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
    """Return the parsed ``template_description.json`` for
    ``template``."""
    api = _api()
    return dict(api.get_metadata(template))


_SPECIES_ALIASES: Mapping[str, tuple[str, ...]] = {
    # Common name → substrings that should match in the
    # descriptor's ``Species`` field (case-insensitive).
    "human":     ("homo sapiens", "human"),
    "macaque":   ("macaca", "macaque", "rhesus"),
    "marmoset":  ("callithrix", "marmoset"),
    "rat":       ("rattus", "rat"),
    "mouse":     ("mus musculus", "mouse"),
}


def available_templates(species: str | None = None) -> list[str]:
    """List every template templateflow indexes.

    If ``species`` is given, only templates whose
    ``template_description.json`` ``Species`` field matches are
    returned. Both common names (``"human"``, ``"macaque"``,
    ``"mouse"``, ``"rat"``, ``"marmoset"``) and scientific names
    (``"homo sapiens"``, etc.) are accepted, case-insensitively.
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
    """List the atlases templateflow indexes for a given
    template (or every atlas-bearing file if ``template`` is
    None).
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

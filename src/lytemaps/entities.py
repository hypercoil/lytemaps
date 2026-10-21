"""Canonical entity vocabulary for lytemaps queries.

Both templateflow and neuromaps organise their resources by a
BIDS-like grammar, but the two grammars disagree on entity names
and on which entities are even meaningful for which queries.
This module reconciles them under a single canonical vocabulary
that the rest of lytemaps uses internally.

The canonical names (mostly aligned with templateflow's filename
grammar) and their accepted aliases are:

- ``template``        -- canonical for template ID (``fsLR``,
                        ``MNI152NLin2009cAsym``, ``NMT31Sym``, ...)
- ``atlas``           -- parcellation name (``Schaefer2018``,
                        ``Lausanne2018``, ``HCP``, ...)
- ``cohort``          -- developmental cohort index
- ``density``         (alias: ``den``) -- surface vertex density
                        (``32k``, ``164k``, ...)
- ``resolution``      (alias: ``res``) -- volume voxel size
                        (``1``, ``2``, ...)
- ``hemi``            -- ``L`` / ``R``
- ``desc``            -- free-form descriptor
- ``suffix``          -- file suffix (``T1w``, ``pial``, ``dseg``,
                        ``xfm``, ...)
- ``extension``       -- file extension (``.nii.gz``, ``.surf.gii``,
                        ``.label.gii``, ...)
- ``label``           -- tissue/region label (``GM``, ``WM``, ...)
- ``scale``           -- Schaefer/Lausanne scale
- ``segmentation``    -- atlas variant (``7n``, ``17n``, ``aparc``)
- ``space``           -- coordinate-system identifier; meaningful
                        on its own only for annotations and
                        transforms (see below)
- ``source``          -- annotation provenance (neuromaps-only)
- ``tags``            -- annotation tag list (neuromaps-only)
- ``from_template``,
  ``to_template``,
  ``mode``            -- transform-file entities

Context-sensitive aliasing
==========================

The neuromaps annotation namespace uses ``space=`` to mean "the
template the annotation lives in" -- that is, ``space=`` is a
synonym of ``template=`` in annotation queries. Templateflow
treats ``space=`` and ``template=`` as *both* meaningful and
distinct (e.g., a Schaefer file under ``tpl-fsLR`` with
``space-MNI152NLin6Asym`` recording the resampling target).

To disambiguate, ``normalise`` and ``validate_query`` take a
``context=`` argument:

- ``context='template'`` (default) -- ``space=`` is rewritten to
  ``template=``. This is the templateflow-flavoured default.
- ``context='annotation'`` -- ``space=`` stays as a separate
  canonical entity.
- ``context='atlas'`` -- same as ``'template'`` (atlases live
  inside templates).
- ``context='transform'`` -- ``space=`` stays as-is (it can
  denote either the source or target space depending on the
  containing call).

The contextual map is :data:`CONTEXT_ALIASES`.
"""
from __future__ import annotations

from typing import Any, Final, Literal, Mapping

# ---------------------------------------------------------------------------
# The vocabulary
# ---------------------------------------------------------------------------


CANONICAL_ENTITIES: Final[frozenset[str]] = frozenset(
    {
        "template",
        "atlas",
        "cohort",
        "density",
        "resolution",
        "hemi",
        "desc",
        "suffix",
        "extension",
        "label",
        "scale",
        "segmentation",
        "space",
        "source",
        "tags",
        "from_template",
        "to_template",
        "mode",
    }
)
"""The full canonical vocabulary. Every accepted query key
normalises to one of these names."""


ALIASES: Final[Mapping[str, str]] = {
    # neuromaps shorthand
    "den": "density",
    "res": "resolution",
    # templateflow's keyword for the from/to entities on xfm files
    # is "from"/"to", but ``from`` is a Python reserved word; the
    # canonical names spell it out.
    "from": "from_template",
    "to": "to_template",
}
"""Aliases applied to *every* query, regardless of context."""


Context = Literal["template", "atlas", "annotation", "transform", "surface"]


CONTEXT_ALIASES: Final[Mapping[Context, Mapping[str, str]]] = {
    "template": {"space": "template"},
    "atlas": {"space": "template"},
    "surface": {},
    "annotation": {},
    "transform": {},
}
"""Context-sensitive aliases applied on top of :data:`ALIASES`.
For ``template`` and ``atlas`` contexts, ``space=`` is rewritten
to ``template=`` -- the templateflow shorthand where "MNI152
space" means "the MNI152 template." For ``surface``,
``annotation`` and ``transform`` contexts, ``space=`` stays as a
distinct canonical entity: it filters the BIDS ``space-X``
filename entity, which on surfaces distinguishes the bare
template-native sphere from registered counterparts
(``tpl-fsaverage_space-fsLR_..._sphere.surf.gii``)."""


HEMI_VALUES: Final[frozenset[str]] = frozenset({"L", "R"})
"""Accepted values for the ``hemi`` entity. Hemisphere ``B``
(both) is intentionally rejected -- callers asking for both
hemispheres pass ``hemi=None`` (no constraint)."""


MODE_VALUES: Final[frozenset[str]] = frozenset({"image", "points"})
"""Accepted values for the ``mode`` entity on transform files."""


# ---------------------------------------------------------------------------
# Required-entity rules per fetch type
# ---------------------------------------------------------------------------


_REQUIRED_BY_CONTEXT: Final[Mapping[Context, frozenset[str]]] = {
    "template": frozenset({"template"}),
    "atlas": frozenset({"template", "atlas"}),
    "annotation": frozenset(),  # any subset is permissible
    "transform": frozenset({"from_template", "to_template"}),
    "surface": frozenset({"template", "hemi"}),
}
"""Minimum entity set every fetch type requires."""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def normalise(
    query: Mapping[str, Any],
    *,
    context: Context = "template",
) -> dict[str, Any]:
    """Normalise a free-form query to canonical entity names.

    - ``None``-valued entries are dropped.
    - Aliases (``den`` → ``density``, ``res`` → ``resolution``,
      ``from`` → ``from_template``, ``to`` → ``to_template``)
      are rewritten.
    - Context-sensitive aliases apply on top: in template/atlas/
      surface contexts, ``space=`` is treated as
      ``template=``; in annotation/transform contexts it
      stays as ``space``.
    - Any key that doesn't resolve to a canonical entity raises
      ``ValueError`` with a hint listing the canonical names.

    Parameters
    ----------
    query : Mapping[str, Any]
        The raw user query.
    context : Context
        Disambiguates context-sensitive aliasing. Defaults to
        ``'template'``, the templateflow-flavoured idiom.

    Returns
    -------
    dict[str, Any]
        The canonicalised query, ready for backend dispatch.

    Raises
    ------
    ValueError
        If a key resolves to no canonical name.
    """
    context_aliases = CONTEXT_ALIASES.get(context, {})
    out: dict[str, Any] = {}
    for raw_key, value in query.items():
        canonical = ALIASES.get(
            raw_key,
            context_aliases.get(raw_key, raw_key),
        )
        if canonical not in CANONICAL_ENTITIES:
            raise ValueError(
                f"Unknown entity {raw_key!r} (resolved to "
                f"{canonical!r}); canonical entities are: "
                f"{sorted(CANONICAL_ENTITIES)}."
            )
        # ``None`` values are dropped in every context except
        # ``surface``, where ``space=None`` is *meaningful* -- it
        # filters for files with no ``space-X`` filename entity
        # (the bare template-native surface, e.g. fsLR's
        # ``tpl-fsLR_..._sphere.surf.gii`` as opposed to the
        # ``tpl-fsLR_space-fsaverage_..._sphere.surf.gii``
        # registered counterpart). This propagates the templateflow
        # API's ``space=None`` filtering semantics one layer up.
        if value is None and not (
            context == "surface" and canonical == "space"
        ):
            continue
        out[canonical] = value
    return out


def validate_query(
    query: Mapping[str, Any],
    *,
    fetch_type: Context,
) -> None:
    """Validate a canonicalised query against the rules for its
    fetch type.

    Checks:
    - Required entities are present.
    - ``hemi`` is one of ``'L'`` / ``'R'`` if supplied.
    - ``mode`` is one of ``'image'`` / ``'points'`` if supplied.
    - ``resolution`` is coerceable to int.
    - Surface queries that supply ``extension`` accept GIfTI-
      compatible extensions only.

    Parameters
    ----------
    query : Mapping[str, Any]
        A *canonicalised* query (use :func:`normalise` first).
    fetch_type : Context
        Which fetch is being performed.

    Raises
    ------
    ValueError
        On any rule violation, with an actionable message.
    """
    required = _REQUIRED_BY_CONTEXT.get(fetch_type, frozenset())
    missing = required - query.keys()
    if missing:
        raise ValueError(
            f"{fetch_type!r} fetches require entity(ies) "
            f"{sorted(missing)}; got {sorted(query.keys())}."
        )

    hemi = query.get("hemi")
    if hemi is not None and hemi not in HEMI_VALUES:
        raise ValueError(
            f"hemi must be one of {sorted(HEMI_VALUES)}; "
            f"got {hemi!r}."
        )

    mode = query.get("mode")
    if mode is not None and mode not in MODE_VALUES:
        raise ValueError(
            f"mode must be one of {sorted(MODE_VALUES)}; "
            f"got {mode!r}."
        )

    res = query.get("resolution")
    if res is not None:
        try:
            int(res)
        except (TypeError, ValueError):
            raise ValueError(
                f"resolution must be coerceable to int; got "
                f"{res!r} of type {type(res).__name__}."
            ) from None

    if fetch_type == "surface":
        ext = query.get("extension")
        if ext is not None and not (
            str(ext).endswith(".surf.gii")
            or str(ext).endswith(".func.gii")
            or str(ext).endswith(".shape.gii")
            or str(ext).endswith(".label.gii")
        ):
            raise ValueError(
                f"surface fetches expect a GIfTI extension "
                f"(.surf.gii/.func.gii/.shape.gii/.label.gii); "
                f"got {ext!r}."
            )


__all__ = [
    "ALIASES",
    "CANONICAL_ENTITIES",
    "CONTEXT_ALIASES",
    "Context",
    "HEMI_VALUES",
    "MODE_VALUES",
    "normalise",
    "validate_query",
]

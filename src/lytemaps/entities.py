"""Canonical entity vocabulary of lytemaps queries.

templateflow and neuromaps name their resources by BIDS-like grammars
that differ in entity names, and in which entities apply to which
queries. Queries are normalised to one canonical vocabulary, mostly that
of templateflow filenames:

- ``template``: template identifier (``fsLR``, ``MNI152NLin2009cAsym``,
  ``NMT31Sym``, ...)
- ``atlas``: parcellation name (``Schaefer2018``, ``Lausanne2018``,
  ``HCP``, ...)
- ``cohort``: developmental cohort index
- ``density`` (alias ``den``): surface vertex density (``32k``, ``164k``,
  ...)
- ``resolution`` (alias ``res``): templateflow resolution index of a
  volume (``1``, ``2``, ...)
- ``hemi``: ``L`` or ``R``
- ``desc``: free-form descriptor
- ``suffix``: file suffix (``T1w``, ``pial``, ``dseg``, ``xfm``, ...)
- ``extension``: file extension (``.nii.gz``, ``.surf.gii``, ...)
- ``label``: tissue or region label (``GM``, ``WM``, ...)
- ``scale``: Schaefer or Lausanne scale
- ``segmentation``: atlas variant (``7n``, ``17n``, ``aparc``)
- ``space``: coordinate space, by context (see below)
- ``source``, ``tags``: annotation provenance and tags (neuromaps only)
- ``from_template`` (alias ``from``), ``to_template`` (alias ``to``),
  ``mode``: transform entities

The meaning of ``space`` depends on the context, the ``context`` argument
of :func:`normalise` and the ``fetch_type`` of :func:`validate_query`
(:data:`CONTEXT_ALIASES`):

- ``'template'`` (the default) and ``'atlas'``: ``space`` is rewritten to
  ``template``.
- ``'surface'``: ``space`` is a separate entity, selecting a registered
  sphere (``space='fsLR'``) or, with ``space=None``, the template-native
  sphere.
- ``'annotation'``: ``space`` is a separate entity, the template of the
  annotation.
- ``'transform'``: ``space`` is kept, and denotes the source or the target
  space, depending on the call.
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
"""Canonical entity names; every accepted query key normalises to one."""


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
"""Kind of resource a query asks for.

The context selects the aliases (:data:`CONTEXT_ALIASES`) and the required
entities of the query.
"""


CONTEXT_ALIASES: Final[Mapping[Context, Mapping[str, str]]] = {
    "template": {"space": "template"},
    "atlas": {"space": "template"},
    "surface": {},
    "annotation": {},
    "transform": {},
}
"""Aliases applied per context, after :data:`ALIASES`.

In the ``template`` and ``atlas`` contexts, ``space`` is rewritten to
``template``, after the templateflow usage in which "MNI152 space" means
the MNI152 template. In the ``surface``, ``annotation`` and ``transform``
contexts, ``space`` is a canonical entity of its own: it filters on the
BIDS ``space-X`` filename entity, which for surfaces distinguishes the
template-native sphere from registered spheres
(``tpl-fsaverage_space-fsLR_..._sphere.surf.gii``).
"""


HEMI_VALUES: Final[frozenset[str]] = frozenset({"L", "R"})
"""Accepted values of the ``hemi`` entity.

``'B'`` (both hemispheres) is not accepted; ``hemi=None`` places no
constraint on the hemisphere.
"""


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

    - Entries that are None are dropped, except ``space`` in the surface
      context, where ``space=None`` selects the template-native surface.
    - The aliases of :data:`ALIASES` (``den``, ``res``, ``from``, ``to``) are
      rewritten, then those of :data:`CONTEXT_ALIASES`: in the template and
      atlas contexts ``space`` becomes ``template``.

    Parameters
    ----------
    query
        Query, by entity name or alias.
    context
        Kind of resource, which selects the context aliases.

    Returns
    -------
    dict[str, Any]
        The canonicalised query.

    Raises
    ------
    ValueError
        If a key resolves to no canonical entity; the message lists the
        canonical entities.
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
    """Validate a canonicalised query against the rules of its fetch type.

    The rules:

    - the entities required by `fetch_type` are present (``template`` for
      template queries; ``template`` and ``atlas`` for atlas queries;
      ``template`` and ``hemi`` for surface queries; ``from_template`` and
      ``to_template`` for transform queries);
    - ``hemi``, if given, is ``'L'`` or ``'R'``;
    - ``mode``, if given, is ``'image'`` or ``'points'``;
    - ``resolution``, if given, converts to int;
    - for surface queries, ``extension``, if given, is a GIFTI extension
      (``.surf.gii``, ``.func.gii``, ``.shape.gii`` or ``.label.gii``).

    Parameters
    ----------
    query
        Query canonicalised by :func:`normalise`.
    fetch_type
        Kind of resource.

    Raises
    ------
    ValueError
        If a rule is broken.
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

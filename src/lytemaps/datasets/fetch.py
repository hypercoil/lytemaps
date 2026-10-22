"""Unified fetcher over the templateflow and OSF backends.

:func:`fetch` routes a query by its context:

1. Annotation queries (``context='annotation'``) skip templateflow, which
   does not index the neuromaps annotation corpus, and go to the OSF
   backend.
2. Template, surface, atlas and transform queries are matched against
   templateflow's local index. On a match, the files are downloaded from
   templateflow's S3 store; otherwise the query goes to the OSF backend.
3. A query that no backend matches raises ``FileNotFoundError``.

Matching is offline; only the matched backend downloads.

The OSF backend of the unified fetcher is not currently implemented and
matches no query. OSF resources are fetched with
:func:`~lytemaps.datasets.fetch_atlas`,
:func:`~lytemaps.datasets.fetch_annotation`,
:func:`~lytemaps.datasets.fetch_civet` and
:func:`~lytemaps.datasets.fetch_regfusion`.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Literal, Mapping

from ..entities import Context, normalise, validate_query
from ..types import (
    AnnotationSpec,
    AtlasSpec,
    Source,
    Spec,
    SurfaceSpec,
    TemplateSpec,
    TransformSpec,
)
from . import templateflow as tf_backend

FetchReturn = Path | list[Path] | Spec | list[Spec]
"""Return type of the fetchers: a path or spec, or a list of them."""


def _spec_class_for(context: Context) -> type[Spec]:
    """Return the Spec subclass appropriate for a fetch type."""
    return {
        "template": TemplateSpec,
        "surface": SurfaceSpec,
        "atlas": AtlasSpec,
        "annotation": AnnotationSpec,
        "transform": TransformSpec,
    }.get(context, TemplateSpec)


def _build_spec(
    path: Path,
    query: Mapping[str, Any],
    source: Source,
    context: Context,
) -> Spec:
    """Build a typed Spec for one returned path.

    Only the entity keys the Spec subclass knows about are
    forwarded; unknown keys go into ``metadata`` so callers can
    still recover them.
    """
    cls = _spec_class_for(context)
    # Inspect which fields the spec class declares.
    field_names = {f.name for f in cls.__dataclass_fields__.values()}
    kwargs: dict[str, Any] = {"path": path, "source": source}
    extras: list[tuple[str, Any]] = []
    for k, v in query.items():
        if k in field_names:
            kwargs[k] = v
        else:
            extras.append((k, v))
    if extras:
        kwargs["metadata"] = tuple(extras)
    return cls(**kwargs)


def _shape_return(
    paths: list[Path],
    *,
    query: Mapping[str, Any],
    source: Source,
    context: Context,
    as_spec: bool,
) -> FetchReturn:
    """Collapse a list of paths to the conventional return shape.

    - 1 path, ``as_spec=False`` -> ``Path``
    - 1 path, ``as_spec=True`` -> single Spec
    - N paths, ``as_spec=False`` -> ``list[Path]``
    - N paths, ``as_spec=True`` -> ``list[Spec]``
    """
    if as_spec:
        specs = [_build_spec(p, query, source, context) for p in paths]
        return specs[0] if len(specs) == 1 else specs
    return paths[0] if len(paths) == 1 else paths


# ---------------------------------------------------------------------------
# OSF backend stub
# ---------------------------------------------------------------------------
#
# OSF fetches are handled by pooch in ``atlases.py`` and
# ``annotations.py``; the unified fetcher does not yet route to them.


class _OSFMatchResult:
    """Match result of the OSF backend stub, which matches no query."""

    found: bool = False


def _try_osf(query: Mapping[str, Any], context: Context) -> _OSFMatchResult:
    """Return a result that matches no query."""
    return _OSFMatchResult()


# ---------------------------------------------------------------------------
# Public unified fetcher
# ---------------------------------------------------------------------------


def fetch(
    query: Mapping[str, Any],
    *,
    context: Context = "template",
    as_spec: bool = False,
    data_dir: Path | None = None,
    verbose: int = 1,
) -> FetchReturn:
    """Resolve a query against the templateflow and OSF backends.

    Parameters
    ----------
    query
        Entities to match; aliases (``den``, ``res``, ``space``) are accepted
        and normalised with :func:`lytemaps.entities.normalise`. Entries that
        are None are dropped, except ``space`` in the surface context.
    context
        Kind of resource: ``'template'``, ``'surface'``, ``'atlas'``,
        ``'annotation'`` or ``'transform'``.
    as_spec
        If True, return :class:`~lytemaps.types.Spec` objects rather than
        paths.
    data_dir
        Cache directory. Currently unused: templateflow caches in
        ``$TEMPLATEFLOW_HOME``.
    verbose
        Verbosity. Currently unused.

    Returns
    -------
    FetchReturn
        A path, or a list of paths if several files match; specs instead if
        `as_spec`.

    Raises
    ------
    FileNotFoundError
        If no backend matches.
    ValueError
        If the query is not valid (see
        :func:`lytemaps.entities.validate_query`).
    """
    q = normalise(query, context=context)
    validate_query(q, fetch_type=context)

    # 1. Annotation queries skip templateflow entirely.
    if context != "annotation":
        tf_match = tf_backend.try_match(q)
        if tf_match.found:
            paths = tf_backend.fetch(q)
            return _shape_return(
                paths,
                query=q,
                source="templateflow",
                context=context,
                as_spec=as_spec,
            )

    # 2. OSF fallback; the stub matches no query.
    osf_match = _try_osf(q, context)
    if osf_match.found:
        raise NotImplementedError(
            "The unified fetcher does not fetch from OSF. Use "
            "fetch_atlas, fetch_annotation, fetch_civet or "
            "fetch_regfusion."
        )

    # 3. Nothing matched.
    if context == "annotation":
        tried = "templateflow and OSF"
    else:
        tried = (
            "templateflow (the OSF backend is not implemented)"
        )
    raise FileNotFoundError(
        f"No backend matched query {dict(q)} for context "
        f"{context!r}. Tried: {tried}."
    )


# ---------------------------------------------------------------------------
# Public single-purpose fetchers
# ---------------------------------------------------------------------------


def fetch_template(
    template: str,
    *,
    suffix: str | None = None,
    hemi: str | None = None,
    density: str | None = None,
    resolution: int | None = None,
    desc: str | None = None,
    cohort: int | None = None,
    label: str | None = None,
    extension: str | None = None,
    data_dir: Path | None = None,
    as_spec: bool = False,
    verbose: int = 1,
) -> FetchReturn:
    """Fetch a template file (surface mesh, volume, mask, ...).

    See :func:`fetch` for the routing between backends.

    Parameters
    ----------
    template
        Template identifier (``'fsLR'``, ``'MNI152NLin2009cAsym'``, ...).
    suffix
        File suffix (``'T1w'``, ``'mask'``, ``'midthickness'``, ...).
    hemi
        Hemisphere, ``'L'`` or ``'R'``.
    density
        Vertex density of a surface (``'32k'``, ...).
    resolution
        Templateflow resolution index of a volume.
    desc
        ``desc-`` entity (``'brain'``, ...).
    cohort
        Cohort index of a template with several cohorts.
    label
        ``label-`` entity (``'GM'``, ...).
    extension
        File extension, including the leading dot.
    data_dir
        Cache directory. Currently unused: templateflow caches in
        ``$TEMPLATEFLOW_HOME``.
    as_spec
        If True, return :class:`~lytemaps.types.Spec` objects rather than
        paths.
    verbose
        Verbosity. Currently unused.

    Returns
    -------
    FetchReturn
        A path, or a list of paths if several files match; specs instead if
        `as_spec`.

    Raises
    ------
    FileNotFoundError
        If no backend matches.
    ValueError
        If the query is not valid (see
        :func:`lytemaps.entities.validate_query`).
    """
    return fetch(
        {
            "template": template,
            "suffix": suffix,
            "hemi": hemi,
            "density": density,
            "resolution": resolution,
            "desc": desc,
            "cohort": cohort,
            "label": label,
            "extension": extension,
        },
        context="template",
        as_spec=as_spec,
        data_dir=data_dir,
        verbose=verbose,
    )


def fetch_surface(
    template: str,
    *,
    density: str | None = None,
    hemi: str | None = None,
    suffix: str = "midthickness",
    extension: str = ".surf.gii",
    cohort: int | None = None,
    desc: str | None = None,
    space: str | None = None,
    data_dir: Path | None = None,
    as_spec: bool = False,
    verbose: int = 1,
) -> FetchReturn:
    """Fetch a GIFTI surface mesh of a template.

    Parameters
    ----------
    template
        Template identifier (``'fsLR'``, ``'fsaverage'``, ...).
    density
        Vertex density (``'32k'``, ``'164k'``, ...).
    hemi
        Hemisphere, ``'L'`` or ``'R'``; required.
    suffix
        Surface type: ``'midthickness'``, ``'pial'``, ``'white'``,
        ``'inflated'``, ``'sphere'``, ...
    extension
        File extension.
    cohort
        Cohort index of a template with several cohorts.
    desc
        ``desc-`` entity.
    space
        Template to which the surface is registered: with
        ``template='fsaverage'``, ``suffix='sphere'`` and ``space='fsLR'``,
        the fsaverage sphere registered to fsLR
        (``tpl-fsaverage_space-fsLR_..._sphere.surf.gii``). None selects the
        template-native surface.
    data_dir
        Cache directory. Currently unused: templateflow caches in
        ``$TEMPLATEFLOW_HOME``.
    as_spec
        If True, return :class:`~lytemaps.types.Spec` objects rather than
        paths.
    verbose
        Verbosity. Currently unused.

    Returns
    -------
    FetchReturn
        A path, or a list of paths if several files match; specs instead if
        `as_spec`.

    Raises
    ------
    FileNotFoundError
        If no backend matches.
    ValueError
        If the query is not valid (see
        :func:`lytemaps.entities.validate_query`).
    """
    return fetch(
        {
            "template": template,
            "density": density,
            "hemi": hemi,
            "suffix": suffix,
            "extension": extension,
            "cohort": cohort,
            "desc": desc,
            "space": space,
        },
        context="surface",
        as_spec=as_spec,
        data_dir=data_dir,
        verbose=verbose,
    )


def fetch_atlas_keyword(
    template: str,
    atlas: str,
    *,
    scale: int | None = None,
    segmentation: str | None = None,
    desc: str | None = None,
    hemi: str | None = None,
    density: str | None = None,
    resolution: int | None = None,
    extension: str | None = None,
    data_dir: Path | None = None,
    as_spec: bool = False,
    verbose: int = 1,
) -> FetchReturn:
    """Fetch a parcellation attached to a template.

    The neuromaps-compatible form, ``fetch_atlas(atlas, density)``, is
    :func:`lytemaps.datasets.atlases.fetch_atlas`.

    Parameters
    ----------
    template
        Template identifier.
    atlas
        Atlas name (``'Schaefer2018'``, ``'HCP'``, ...).
    scale
        Scale of an atlas published at several resolutions.
    segmentation
        Atlas variant (``'7n'``, ``'17n'``, ...).
    desc
        ``desc-`` entity (``'400Parcels7Networks'``, ...).
    hemi
        Hemisphere, ``'L'`` or ``'R'``.
    density
        Vertex density of a surface atlas.
    resolution
        Templateflow resolution index of a volume atlas.
    extension
        File extension.
    data_dir
        Cache directory. Currently unused: templateflow caches in
        ``$TEMPLATEFLOW_HOME``.
    as_spec
        If True, return :class:`~lytemaps.types.Spec` objects rather than
        paths.
    verbose
        Verbosity. Currently unused.

    Returns
    -------
    FetchReturn
        A path, or a list of paths if several files match; specs instead if
        `as_spec`.

    Raises
    ------
    FileNotFoundError
        If no backend matches.
    ValueError
        If the query is not valid (see
        :func:`lytemaps.entities.validate_query`).
    """
    return fetch(
        {
            "template": template,
            "atlas": atlas,
            "scale": scale,
            "segmentation": segmentation,
            "desc": desc,
            "hemi": hemi,
            "density": density,
            "resolution": resolution,
            "extension": extension,
        },
        context="atlas",
        as_spec=as_spec,
        data_dir=data_dir,
        verbose=verbose,
    )


def fetch_transform(
    from_template: str,
    to_template: str,
    *,
    mode: Literal["image", "points"] = "image",
    suffix: str = "xfm",
    extension: str | None = None,
    data_dir: Path | None = None,
    as_spec: bool = False,
    verbose: int = 1,
) -> FetchReturn:
    """Fetch the templateflow transform from `from_template` to `to_template`.

    Parameters
    ----------
    from_template
        Source template identifier.
    to_template
        Target template identifier.
    mode
        What the transform applies to, ``'image'`` or ``'points'``.
    suffix
        File suffix.
    extension
        File extension (``'.h5'``, ``'.mat'``, ``'.txt'``).
    data_dir
        Cache directory. Currently unused: templateflow caches in
        ``$TEMPLATEFLOW_HOME``.
    as_spec
        If True, return :class:`~lytemaps.types.Spec` objects rather than
        paths.
    verbose
        Verbosity. Currently unused.

    Returns
    -------
    FetchReturn
        A path, or a list of paths if several files match; specs instead if
        `as_spec`.

    Raises
    ------
    FileNotFoundError
        If no backend matches.
    ValueError
        If a template is empty, or the query is not valid (see
        :func:`lytemaps.entities.validate_query`).
    """
    if not from_template or not to_template:
        raise ValueError(
            f"fetch_transform requires non-empty from_template "
            f"and to_template; got "
            f"from_template={from_template!r}, "
            f"to_template={to_template!r}."
        )
    # templateflow's xfm files live under the *target* template's
    # directory (``tpl-<to_template>/.../from-<from_template>...``).
    # The filename does not encode a ``to-`` entity -- it's
    # implicit in the directory. We pass both ``template`` and
    # ``to_template`` so the validation contract is satisfied;
    # the templateflow adapter drops the redundant ``to_template``
    # before hitting pyBIDS.
    return fetch(
        {
            "template": to_template,
            "from_template": from_template,
            "to_template": to_template,
            "mode": mode,
            "suffix": suffix,
            "extension": extension,
        },
        context="transform",
        as_spec=as_spec,
        data_dir=data_dir,
        verbose=verbose,
    )


# ---------------------------------------------------------------------------
# Catalog introspection
# ---------------------------------------------------------------------------


def available_templates(species: str | None = None) -> list[str]:
    """List the templates known to lytemaps, sorted.

    These are the templateflow templates and the OSF-only template
    ``'civet'``.

    Parameters
    ----------
    species
        If given, keep the templates of this species (see
        :func:`lytemaps.datasets.templateflow.available_templates`);
        ``'civet'`` is kept for ``'human'`` and ``'homo sapiens'``.

    Returns
    -------
    list of str
        Template identifiers.
    """
    out = list(tf_backend.available_templates(species=species))
    # The OSF-only set: CIVET is the only one not in templateflow.
    if species is None or species.lower() in {"human", "homo sapiens"}:
        if "civet" not in out:
            out.append("civet")
    return sorted(out)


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
    return tf_backend.available_atlases(template=template)


def template_description(template: str) -> dict[str, Any]:
    """Return the templateflow ``template_description.json`` of `template`.

    Parameters
    ----------
    template
        Templateflow template identifier.

    Returns
    -------
    dict[str, Any]
        The template description.
    """
    return tf_backend.get_metadata(template)


def template_citations(
    template: str, *, bibtex: bool = False,
) -> tuple[str, ...]:
    """Return the citations of `template`.

    Parameters
    ----------
    template
        Templateflow template identifier.
    bibtex
        If True, return BibTeX entries resolved by templateflow, one network
        request per citation; else the DOIs and URLs of the
        ``ReferencesAndLinks`` field of the description.

    Returns
    -------
    tuple of str
        The citations.
    """
    md = tf_backend.get_metadata(template)
    refs = md.get("ReferencesAndLinks", ())
    if isinstance(refs, str):
        refs = (refs,)
    refs = tuple(refs)
    if not bibtex:
        return refs
    api = tf_backend._api()
    return tuple(api.get_citations(template, bibtex=True))


__all__ = [
    "FetchReturn",
    "available_atlases",
    "available_templates",
    "fetch",
    "fetch_atlas_keyword",
    "fetch_surface",
    "fetch_template",
    "fetch_transform",
    "template_citations",
    "template_description",
]

"""The unified fetcher: templateflow first, mirror fallback.

Every new lytemaps public fetcher routes through :func:`fetch`.
The routing rules (per SPEC §7):

1. Annotation queries (``context='annotation'``, ``source=`` is
   discriminating) go straight to the mirror backend —
   templateflow doesn't carry the neuromaps annotation corpus.
2. Template / atlas / surface / transform queries try
   templateflow first (offline ``ls``). On match, fetch from
   templateflow's S3. On an index miss *or* a fetch-time download
   failure (S3 outage), fall back to the Dataverse+Zenodo mirror.
3. If neither backend matches, raise ``FileNotFoundError`` with
   a diagnostic naming what was tried.

Each backend's match-attempt is offline (consults its index, not
the network); only the chosen backend actually downloads. A query
served by the mirror is tagged ``source='mirror'`` — the honesty
signal that its bytes may differ from templateflow's for a
redundancy-copy space (§4.2).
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
from . import mirror as mirror_backend
from . import templateflow as tf_backend

FetchReturn = Path | list[Path] | Spec | list[Spec]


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

    - 1 path, ``as_spec=False`` → ``Path``
    - 1 path, ``as_spec=True`` → single Spec
    - N paths, ``as_spec=False`` → ``list[Path]``
    - N paths, ``as_spec=True`` → ``list[Spec]``
    """
    if as_spec:
        specs = [_build_spec(p, query, source, context) for p in paths]
        return specs[0] if len(specs) == 1 else specs
    return paths[0] if len(paths) == 1 else paths


# ---------------------------------------------------------------------------
# Fallback plumbing
# ---------------------------------------------------------------------------


def _log_fallback(
    query: Mapping[str, Any], exc: Exception, verbose: int,
) -> None:
    """Note a templateflow fetch failure before dropping to the mirror.

    Emitted only when ``verbose`` — a templateflow S3 outage is not an
    error the caller needs to see if the mirror then serves the file.
    """
    if verbose:
        print(
            f"templateflow fetch failed for {dict(query)} "
            f"({type(exc).__name__}: {exc}); falling back to the "
            f"Dataverse+Zenodo mirror."
        )


def _license_gate(query: Mapping[str, Any], match: Any) -> None:
    """Licence-acceptance gate for gated mirror resources.

    A no-op placeholder wired into the fetch path now; M6 fills it in
    (:mod:`lytemaps.datasets.licenses`) to raise
    ``LicenseAcceptanceRequired`` for HCP-lineage groups without a
    recorded acceptance.
    """
    return None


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
    """Resolve a query against templateflow + OSF backends.

    Parameters
    ----------
    query : Mapping[str, Any]
        Free-form query; aliases (``den=``, ``res=``, ``space=``)
        are accepted and normalised.
    context : Context
        Disambiguates the query: ``'template'``, ``'surface'``,
        ``'atlas'``, ``'annotation'``, or ``'transform'``.
    as_spec : bool
        When True, return typed :class:`~lytemaps.types.Spec`
        objects instead of bare paths.
    data_dir : Path, optional
        Override for the OSF cache directory. Templateflow's
        cache obeys ``$TEMPLATEFLOW_HOME`` regardless of this.
    verbose : int
        Verbosity passed through to the chosen backend.

    Returns
    -------
    Path | list[Path] | Spec | list[Spec]
        Single Path/Spec when one file matches; list of those
        otherwise.

    Raises
    ------
    FileNotFoundError
        If neither backend has a match.
    ValueError
        On query validation failure (missing entities, bad
        ``hemi`` value, etc.).
    """
    q = normalise(query, context=context)
    validate_query(q, fetch_type=context)

    # 1. Non-annotation queries try templateflow first (the
    #    byte-authoritative primary). A positive offline match downloads
    #    from templateflow's S3; a fetch-time failure (S3 outage) drops
    #    through to the mirror rather than surfacing to the caller.
    if context != "annotation":
        tf_match = tf_backend.try_match(q)
        if tf_match.found:
            try:
                paths = tf_backend.fetch(q)
                return _shape_return(
                    paths,
                    query=q,
                    source="templateflow",
                    context=context,
                    as_spec=as_spec,
                )
            except Exception as exc:
                _log_fallback(q, exc, verbose)

    # 2. Mirror fallback: a templateflow index miss OR a templateflow
    #    fetch failure both land here (Dataverse -> Zenodo).
    mirror_match = mirror_backend.try_match(q)
    if mirror_match.found:
        _license_gate(q, mirror_match)
        paths = mirror_backend.fetch(q, verbose=verbose)
        return _shape_return(
            paths,
            query=q,
            source="mirror",
            context=context,
            as_spec=as_spec,
        )

    # 3. Nothing matched.
    raise FileNotFoundError(
        f"No backend matched query {dict(q)} for context "
        f"{context!r}. Tried: templateflow, Dataverse, and Zenodo."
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
    """Fetch a template resource (surface mesh, volume, mask, …).

    Templateflow-first. Returns a single Path or a typed
    :class:`~lytemaps.types.TemplateSpec` depending on
    ``as_spec``. See :func:`fetch` for the routing rules.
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
    """Fetch a surface mesh (GIfTI ``.surf.gii``) for a template.

    The canonical "render this" entry point. Defaults: ``suffix=
    'midthickness'``, ``extension='.surf.gii'``. Pass a different
    suffix to retrieve ``pial``/``white``/``inflated``/
    ``sphere``/etc.

    ``space`` selects a registered surface — e.g.
    ``space='fsLR'`` on a ``template='fsaverage'``,
    ``suffix='sphere'`` query returns the fsaverage sphere that
    has been warped onto fsLR's coordinate convention
    (templateflow ships these as ``tpl-fsaverage_space-fsLR_
    hemi-L_den-164k_sphere.surf.gii``). The default ``None``
    excludes the registered files, returning the bare
    template-native sphere.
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
    """Fetch a parcellation/atlas attached to a template.

    This is the templateflow-flavour primary call. The legacy
    :func:`fetch_atlas` (positional ``(atlas, density)``) lives
    in :mod:`lytemaps.datasets.atlases` and is preserved for
    back-compat.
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
    """Fetch a templateflow-indexed transform file (xfm)."""
    if not from_template or not to_template:
        raise ValueError(
            f"fetch_transform requires non-empty from_template "
            f"and to_template; got "
            f"from_template={from_template!r}, "
            f"to_template={to_template!r}."
        )
    # templateflow's xfm files live under the *target* template's
    # directory (``tpl-<to_template>/.../from-<from_template>...``).
    # The filename does not encode a ``to-`` entity — it's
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
    """List templates known to lytemaps.

    Includes every templateflow template (filterable by
    ``species``) plus lytemaps's mirror-only templates (currently
    just ``civet``).
    """
    out = list(tf_backend.available_templates(species=species))
    # The mirror-only set: CIVET is the only one not in templateflow.
    if species is None or species.lower() in {"human", "homo sapiens"}:
        if "civet" not in out:
            out.append("civet")
    return sorted(out)


def available_atlases(template: str | None = None) -> list[str]:
    """List atlases known to lytemaps for a given template."""
    return tf_backend.available_atlases(template=template)


def template_description(template: str) -> dict[str, Any]:
    """Return the templateflow ``template_description.json``
    metadata for ``template``. Raises if the template is not
    in templateflow's index."""
    return tf_backend.get_metadata(template)


def template_citations(
    template: str, *, bibtex: bool = False,
) -> tuple[str, ...]:
    """Return the citations associated with a template.

    By default returns the raw DOI / URL strings from the
    descriptor's ``ReferencesAndLinks`` field. Pass
    ``bibtex=True`` to call templateflow's bibtex-resolving
    helper (network roundtrip per citation).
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

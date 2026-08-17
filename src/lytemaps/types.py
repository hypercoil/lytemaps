"""Typed result objects for lytemaps queries.

A lytemaps fetch returns either a bare ``pathlib.Path`` (the
default, matching templateflow and neuromaps's existing
contracts) or — when the caller passes ``as_spec=True`` — a
typed :class:`Spec` subclass carrying the entity tuple, the
filesystem path, the backend that satisfied the query, and
optional citation/metadata hints.

Specs are frozen dataclasses; the path field gives the concrete
``pathlib.Path``. Specs are deliberately not subclasses of
``Path`` — that would tempt accidental string-coercion and hide
the metadata.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Mapping, Optional

Source = Literal["templateflow", "mirror", "osf", "user"]
"""Which backend produced this spec. ``"templateflow"`` is the
byte-authoritative primary; ``"mirror"`` is the Dataverse+Zenodo
mirror (served either because templateflow doesn't index the
resource, or as a fetch-time fallback when templateflow is
unreachable — see :mod:`lytemaps.datasets.mirror`). ``"osf"`` is
the retired legacy host, kept in the vocabulary for one release.
``"user"`` is reserved for specs the caller constructed directly
(e.g., for a local file they want to feed into a lytemaps
function)."""


@dataclass(frozen=True)
class Spec:
    """Base class for typed fetch results.

    Every concrete subclass carries:

    - ``path`` — the filesystem path to the resource
    - ``source`` — which backend resolved the query
    - ``citation`` — optional tuple of citation strings
    - ``metadata`` — optional free-form metadata mapping

    Plus per-subclass canonical entity fields (see below).
    """

    path: Path
    source: Source
    citation: tuple[str, ...] = ()
    # Stored as a tuple-of-pairs so Spec stays hashable.
    metadata: tuple[tuple[str, Any], ...] = ()

    @property
    def metadata_dict(self) -> Mapping[str, Any]:
        """Return the metadata as a fresh dict view."""
        return dict(self.metadata)

    def __fspath__(self) -> str:
        """Make specs ``os.PathLike`` so they can be passed
        directly to ``open()``, ``nib.load()``, etc."""
        return str(self.path)


@dataclass(frozen=True)
class TemplateSpec(Spec):
    """A resource fetched from the template/atlas backbone.

    Carries the canonical entity tuple for a templateflow- or
    OSF-resolved template file (volume, surface, mask, etc.).

    Attributes
    ----------
    template : str
        The template ID (``"fsLR"``, ``"MNI152NLin2009cAsym"``).
    suffix : str, optional
        The file suffix (``"T1w"``, ``"midthickness"``).
    hemi : str, optional
        Hemisphere code (``"L"``/``"R"``), if surface.
    density : str, optional
        Surface vertex density (``"32k"``, ``"164k"``).
    resolution : int, optional
        Volume voxel size in mm.
    desc : str, optional
        Free-form descriptor.
    cohort : int, optional
        Developmental cohort index.
    extension : str, optional
        File extension including the leading dot.
    """

    template: str = ""
    suffix: Optional[str] = None
    hemi: Optional[str] = None
    density: Optional[str] = None
    resolution: Optional[int] = None
    desc: Optional[str] = None
    cohort: Optional[int] = None
    extension: Optional[str] = None


@dataclass(frozen=True)
class SurfaceSpec(TemplateSpec):
    """A surface-mesh resource (typically ``.surf.gii``).

    The defaults reflect the canonical "render this" surface:
    suffix ``midthickness``, extension ``.surf.gii``.
    """

    suffix: str = "midthickness"
    extension: str = ".surf.gii"


@dataclass(frozen=True)
class AtlasSpec(TemplateSpec):
    """A parcellation/atlas resource attached to a template.

    Attributes
    ----------
    atlas : str
        The atlas name (``"Schaefer2018"``, ``"HCP"``, …).
    scale : int, optional
        Scale parameter for atlases that ship at multiple
        resolutions (Schaefer, Lausanne).
    segmentation : str, optional
        Variant identifier (``"7n"``, ``"17n"``, ``"aparc"``).
    label : str, optional
        Single-label / tissue extractor.
    """

    atlas: str = ""
    scale: Optional[int] = None
    segmentation: Optional[str] = None
    label: Optional[str] = None


@dataclass(frozen=True)
class AnnotationSpec(Spec):
    """A neuromaps annotation (per-vertex or per-voxel brain map).

    Annotations live on OSF and are *not* templateflow content
    today. The canonical identity tuple is
    ``(source, desc, space, den_or_res, hemi)``.

    Attributes
    ----------
    source : str
        Provenance — the toolbox or author+year (``"abagen"``,
        ``"hcps1200"``, ``"neurosynth"``).
    desc : str
        Feature within source (``"genepc1"``, ``"thickness"``).
    space : str
        The template the annotation lives in (``"fsLR"``,
        ``"MNI152"``).
    density : str, optional
        Surface density if ``space`` is a surface.
    resolution : int, optional
        Volume resolution if ``space`` is volumetric.
    hemi : str, optional
        Hemisphere if the annotation is surface-and-split.
    tags : tuple[str, ...]
        Annotation tags (modality, system, frequency band, …).
    """

    source: str = ""
    desc: str = ""
    space: str = ""
    density: Optional[str] = None
    resolution: Optional[int] = None
    hemi: Optional[str] = None
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class TransformSpec(Spec):
    """A transform file (volumetric warp, surface deformation).

    Attributes
    ----------
    from_template : str
        Source template ID.
    to_template : str
        Target template ID.
    mode : str
        ``"image"`` or ``"points"`` — what the transform applies
        to.
    suffix : str
        Always ``"xfm"`` for templateflow transform files.
    extension : str, optional
        File extension (``".h5"``, ``".mat"``, ``".txt"``).
    """

    from_template: str = ""
    to_template: str = ""
    mode: str = "image"
    suffix: str = "xfm"
    extension: Optional[str] = None


# ---------------------------------------------------------------------------
# Construction helper from templateflow's template_description.json
# ---------------------------------------------------------------------------


def template_metadata_from_description(
    description: Mapping[str, Any],
) -> dict[str, Any]:
    """Extract a lytemaps-friendly metadata mapping from a
    templateflow ``template_description.json`` payload.

    The descriptor keys we care about:

    - ``Name`` — long template name
    - ``Identifier`` — canonical template ID
    - ``License`` — license string
    - ``Authors`` — list of authors
    - ``ReferencesAndLinks`` — list of citations or DOI URLs
    - ``Species`` — species string (``"Human"``, ``"Macaque"``)
    - ``Resolution`` — list of resolution values
    - ``RRID`` — research resource identifier

    Returns a flat dict suitable for stuffing into
    ``Spec.metadata``. Citation-shaped entries are *not*
    extracted here (use the dedicated ``citation=`` field on the
    spec for those).
    """
    return {
        k: description[k]
        for k in (
            "Name",
            "Identifier",
            "License",
            "Authors",
            "Species",
            "Resolution",
            "RRID",
        )
        if k in description
    }


def citations_from_description(
    description: Mapping[str, Any],
) -> tuple[str, ...]:
    """Extract the citation tuple from a templateflow descriptor."""
    refs = description.get("ReferencesAndLinks", ())
    if isinstance(refs, str):
        return (refs,)
    return tuple(refs)


__all__ = [
    "AnnotationSpec",
    "AtlasSpec",
    "Source",
    "Spec",
    "SurfaceSpec",
    "TemplateSpec",
    "TransformSpec",
    "citations_from_description",
    "template_metadata_from_description",
]

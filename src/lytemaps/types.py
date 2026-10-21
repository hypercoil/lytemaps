"""Typed results of lytemaps fetches.

A fetch returns a ``pathlib.Path`` by default, as templateflow and
neuromaps do. With ``as_spec=True`` it returns a :class:`Spec` subclass
with the path, the entities of the file, the backend that resolved the
query, and optional citations and metadata.

Specs are frozen dataclasses and implement ``os.PathLike``. They are not
subclasses of ``Path``, so that string coercion cannot drop the metadata
unnoticed.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Mapping, Optional

Source = Literal["templateflow", "osf", "user"]
"""Backend that resolved a spec.

``"user"`` marks a spec that the caller constructed, for example for a
local file.
"""


@dataclass(frozen=True)
class Spec:
    """Base class of typed fetch results.

    Every subclass has the fields of :class:`Spec` and adds the entity
    fields of its kind of resource.
    """

    path: Path
    """Path of the file."""
    source: Source
    """Backend that resolved the query."""
    citation: tuple[str, ...] = ()
    """Citations of the resource (DOIs or URLs)."""
    metadata: tuple[tuple[str, Any], ...] = ()
    """Further metadata as ``(key, value)`` pairs; see
    :attr:`Spec.metadata_dict`."""
    # A tuple of pairs rather than a dict keeps Spec hashable.

    @property
    def metadata_dict(self) -> Mapping[str, Any]:
        """A new dict of :attr:`Spec.metadata`."""
        return dict(self.metadata)

    def __fspath__(self) -> str:
        """Return the path, which makes a spec ``os.PathLike``."""
        return str(self.path)


@dataclass(frozen=True)
class TemplateSpec(Spec):
    """Template file (volume, surface, mask, ...) with its entities."""

    template: str = ""
    """Template identifier (``"fsLR"``, ``"MNI152NLin2009cAsym"``)."""
    suffix: Optional[str] = None
    """File suffix (``"T1w"``, ``"midthickness"``)."""
    hemi: Optional[str] = None
    """Hemisphere of a surface file, ``"L"`` or ``"R"``."""
    density: Optional[str] = None
    """Vertex density of a surface file (``"32k"``, ``"164k"``)."""
    resolution: Optional[int] = None
    """Templateflow resolution index (``res-`` entity) of a volume file."""
    desc: Optional[str] = None
    """Free-form descriptor."""
    cohort: Optional[int] = None
    """Developmental cohort index."""
    extension: Optional[str] = None
    """File extension, including the leading dot."""


@dataclass(frozen=True)
class SurfaceSpec(TemplateSpec):
    """Surface mesh file, by default a midthickness ``.surf.gii``."""

    suffix: str = "midthickness"
    """File suffix (``"midthickness"``, ``"pial"``, ``"sphere"``, ...)."""
    extension: str = ".surf.gii"
    """File extension, including the leading dot."""


@dataclass(frozen=True)
class AtlasSpec(TemplateSpec):
    """Parcellation file attached to a template."""

    atlas: str = ""
    """Atlas name (``"Schaefer2018"``, ``"HCP"``, ...)."""
    scale: Optional[int] = None
    """Scale of an atlas published at several resolutions (Schaefer,
    Lausanne)."""
    segmentation: Optional[str] = None
    """Atlas variant (``"7n"``, ``"17n"``, ``"aparc"``)."""
    label: Optional[str] = None
    """Single label or tissue class."""


@dataclass(frozen=True)
class AnnotationSpec(Spec):
    """neuromaps annotation: a per-vertex or per-voxel brain map.

    Annotations are hosted on OSF, not on templateflow. An annotation is
    identified by ``(source, desc, space, density or resolution, hemi)``.
    """

    source: str = ""
    """Provenance: a toolbox or an author and year (``"abagen"``,
    ``"hcps1200"``, ``"neurosynth"``)."""
    desc: str = ""
    """Feature within the source (``"genepc1"``, ``"thickness"``)."""
    space: str = ""
    """Template of the annotation (``"fsLR"``, ``"MNI152"``)."""
    density: Optional[str] = None
    """Vertex density, if `space` is a surface."""
    resolution: Optional[int] = None
    """Voxel resolution, if `space` is volumetric."""
    hemi: Optional[str] = None
    """Hemisphere of a surface annotation stored per hemisphere."""
    tags: tuple[str, ...] = ()
    """Annotation tags (modality, system, frequency band, ...)."""


@dataclass(frozen=True)
class TransformSpec(Spec):
    """Transform file (volumetric warp, surface deformation)."""

    from_template: str = ""
    """Source template identifier."""
    to_template: str = ""
    """Target template identifier."""
    mode: str = "image"
    """What the transform applies to, ``"image"`` or ``"points"``."""
    suffix: str = "xfm"
    """File suffix; ``"xfm"`` for templateflow transforms."""
    extension: Optional[str] = None
    """File extension (``".h5"``, ``".mat"``, ``".txt"``)."""


# ---------------------------------------------------------------------------
# Construction helper from templateflow's template_description.json
# ---------------------------------------------------------------------------


def template_metadata_from_description(
    description: Mapping[str, Any],
) -> dict[str, Any]:
    """Extract metadata from a templateflow ``template_description.json``.

    The descriptor keys we care about:

    - ``Name`` -- long template name
    - ``Identifier`` -- canonical template ID
    - ``License`` -- license string
    - ``Authors`` -- list of authors
    - ``ReferencesAndLinks`` -- list of citations or DOI URLs
    - ``Species`` -- species string (``"Human"``, ``"Macaque"``)
    - ``Resolution`` -- list of resolution values
    - ``RRID`` -- research resource identifier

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

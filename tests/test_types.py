# -*- coding: utf-8 -*-
"""Tests for ``lytemaps.types`` — frozen Spec dataclasses."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from lytemaps.types import (
    AnnotationSpec,
    AtlasSpec,
    Spec,
    SurfaceSpec,
    TemplateSpec,
    TransformSpec,
    citations_from_description,
    template_metadata_from_description,
)


# ---------------------------------------------------------------------------
# Spec frozen-ness + PathLike conformance
# ---------------------------------------------------------------------------


class TestSpecPathLike:
    def test_spec_is_frozen(self):
        s = TemplateSpec(
            path=Path("/tmp/x.nii.gz"),
            source="templateflow",
            template="fsLR",
        )
        with pytest.raises(Exception):
            s.path = Path("/other")

    def test_spec_is_pathlike(self):
        s = TemplateSpec(
            path=Path("/tmp/x.nii.gz"),
            source="templateflow",
            template="fsLR",
        )
        # os.fspath is the canonical PathLike accessor; it
        # calls __fspath__ which we provided.
        assert os.fspath(s) == "/tmp/x.nii.gz"

    def test_spec_opens_with_open_builtin(self, tmp_path):
        # Real round-trip: a Spec can be passed to open().
        target = tmp_path / "data.txt"
        target.write_text("hello")
        s = TemplateSpec(
            path=target, source="templateflow", template="fsLR",
        )
        # The PathLike protocol means open(s) works.
        with open(s) as fh:
            assert fh.read() == "hello"


# ---------------------------------------------------------------------------
# TemplateSpec / SurfaceSpec / AtlasSpec
# ---------------------------------------------------------------------------


class TestTemplateSpec:
    def test_default_fields(self):
        s = TemplateSpec(
            path=Path("/tmp/x.nii.gz"),
            source="templateflow",
        )
        assert s.template == ""
        assert s.suffix is None
        assert s.hemi is None
        assert s.density is None
        assert s.resolution is None
        assert s.cohort is None

    def test_carries_entity_tuple(self):
        s = TemplateSpec(
            path=Path("/tmp/x.nii.gz"),
            source="templateflow",
            template="MNI152NLin2009cAsym",
            suffix="T1w",
            resolution=1,
            extension=".nii.gz",
        )
        assert s.template == "MNI152NLin2009cAsym"
        assert s.resolution == 1


class TestSurfaceSpec:
    def test_default_suffix_and_extension(self):
        s = SurfaceSpec(
            path=Path("/tmp/x.surf.gii"),
            source="templateflow",
            template="fsLR",
            hemi="L",
        )
        # Surface spec's default suffix is midthickness, extension surf.gii.
        assert s.suffix == "midthickness"
        assert s.extension == ".surf.gii"

    def test_is_subclass_of_template_spec(self):
        # Subclassing lets a TemplateSpec consumer transparently
        # accept a SurfaceSpec.
        s = SurfaceSpec(
            path=Path("/tmp/x.surf.gii"),
            source="templateflow",
            template="fsLR",
            hemi="L",
        )
        assert isinstance(s, TemplateSpec)


class TestAtlasSpec:
    def test_carries_atlas_fields(self):
        s = AtlasSpec(
            path=Path("/tmp/x.dlabel.nii"),
            source="templateflow",
            template="fsLR",
            atlas="Schaefer2018",
            scale=400,
            segmentation="7n",
        )
        assert s.atlas == "Schaefer2018"
        assert s.scale == 400
        assert s.segmentation == "7n"


# ---------------------------------------------------------------------------
# AnnotationSpec
# ---------------------------------------------------------------------------


class TestAnnotationSpec:
    def test_carries_neuromaps_identity_tuple(self):
        s = AnnotationSpec(
            path=Path("/tmp/x.func.gii"),
            source="osf",
            # AnnotationSpec's `source` attribute is overridden
            # to mean provenance; pass it explicitly.
        )
        # The `source` on Spec means backend; AnnotationSpec
        # re-uses the name for annotation provenance — a
        # collision worth fixing if it bites us in practice.
        # For now: confirm the fields exist.
        assert hasattr(s, "desc")
        assert hasattr(s, "space")
        assert hasattr(s, "tags")

    def test_tags_default_empty_tuple(self):
        # Annotation tags default to () to keep the spec hashable.
        s = AnnotationSpec(
            path=Path("/tmp/x.func.gii"),
            source="osf",
        )
        assert s.tags == ()


# ---------------------------------------------------------------------------
# TransformSpec
# ---------------------------------------------------------------------------


class TestTransformSpec:
    def test_carries_from_to_mode(self):
        s = TransformSpec(
            path=Path("/tmp/xfm.h5"),
            source="templateflow",
            from_template="MNI152NLin6Asym",
            to_template="MNI152NLin2009cAsym",
            mode="image",
        )
        assert s.from_template == "MNI152NLin6Asym"
        assert s.to_template == "MNI152NLin2009cAsym"
        assert s.mode == "image"
        assert s.suffix == "xfm"


# ---------------------------------------------------------------------------
# template_description.json parsing
# ---------------------------------------------------------------------------


class TestTemplateDescription:
    SAMPLE = {
        "Name": "fsLR — HCP Conte69",
        "Identifier": "fsLR",
        "License": "CC-BY-4.0",
        "Authors": ["van Essen", "Glasser"],
        "ReferencesAndLinks": [
            "doi:10.1093/cercor/bhr291",
            "https://hcp.example.org",
        ],
        "Species": "Human",
        "Resolution": ["32k", "59k", "164k"],
        "RRID": "SCR_xxxxxxx",
        "ExtraIgnoredKey": "anything",
    }

    def test_extracts_canonical_metadata(self):
        meta = template_metadata_from_description(self.SAMPLE)
        # The selected fields.
        assert meta["Name"] == "fsLR — HCP Conte69"
        assert meta["Identifier"] == "fsLR"
        assert meta["License"] == "CC-BY-4.0"
        assert meta["Species"] == "Human"
        # And it didn't leak the ignored key.
        assert "ExtraIgnoredKey" not in meta
        # Citations aren't part of metadata — they live separately.
        assert "ReferencesAndLinks" not in meta

    def test_citations_from_description(self):
        citations = citations_from_description(self.SAMPLE)
        assert citations == (
            "doi:10.1093/cercor/bhr291",
            "https://hcp.example.org",
        )

    def test_citations_from_string_input(self):
        # Some descriptors give a single string, not a list.
        assert citations_from_description(
            {"ReferencesAndLinks": "doi:1"}
        ) == ("doi:1",)

    def test_citations_from_empty_description(self):
        assert citations_from_description({}) == ()


# ---------------------------------------------------------------------------
# Hashability — needed for spec equality + dict keys
# ---------------------------------------------------------------------------


class TestHashability:
    def test_template_spec_hashable(self):
        a = TemplateSpec(
            path=Path("/tmp/x"),
            source="templateflow",
            template="fsLR",
        )
        b = TemplateSpec(
            path=Path("/tmp/x"),
            source="templateflow",
            template="fsLR",
        )
        # Equal specs hash equally.
        assert hash(a) == hash(b)
        assert a == b
        # And can serve as dict keys.
        assert {a: 1, b: 2} == {a: 2}

    def test_surface_spec_hashable(self):
        a = SurfaceSpec(
            path=Path("/tmp/x.surf.gii"),
            source="templateflow",
            template="fsLR",
            hemi="L",
        )
        hash(a)  # must not raise


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------


class TestPublicSurface:
    def test_module_exports(self):
        import lytemaps.types as mod
        for sym in (
            "Spec",
            "TemplateSpec",
            "SurfaceSpec",
            "AtlasSpec",
            "AnnotationSpec",
            "TransformSpec",
            "template_metadata_from_description",
            "citations_from_description",
        ):
            assert hasattr(mod, sym), f"lytemaps.types missing {sym}"

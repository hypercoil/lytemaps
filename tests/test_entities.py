# -*- coding: utf-8 -*-
"""Tests for ``lytemaps.entities`` — the canonical entity vocab."""
from __future__ import annotations

import pytest

from lytemaps.entities import (
    ALIASES,
    CANONICAL_ENTITIES,
    CONTEXT_ALIASES,
    HEMI_VALUES,
    MODE_VALUES,
    normalise,
    validate_query,
)


# ---------------------------------------------------------------------------
# Vocabulary structure
# ---------------------------------------------------------------------------


class TestVocabulary:
    def test_canonical_entities_is_frozenset(self):
        assert isinstance(CANONICAL_ENTITIES, frozenset)

    def test_all_canonical_aliases_point_into_vocabulary(self):
        for alias_target in ALIASES.values():
            assert alias_target in CANONICAL_ENTITIES, (
                f"Alias target {alias_target!r} not in canonical "
                f"vocabulary"
            )

    def test_all_context_alias_targets_in_vocabulary(self):
        for context, mapping in CONTEXT_ALIASES.items():
            for target in mapping.values():
                assert target in CANONICAL_ENTITIES, (
                    f"Context {context}: target {target!r} not "
                    f"canonical"
                )

    def test_hemi_values(self):
        assert HEMI_VALUES == frozenset({"L", "R"})

    def test_mode_values(self):
        assert MODE_VALUES == frozenset({"image", "points"})


# ---------------------------------------------------------------------------
# Alias rewrites
# ---------------------------------------------------------------------------


class TestNormaliseAliases:
    def test_den_alias_rewrites_to_density(self):
        assert normalise({"template": "fsLR", "den": "32k"}) == {
            "template": "fsLR",
            "density": "32k",
        }

    def test_res_alias_rewrites_to_resolution(self):
        assert normalise({"template": "MNI152", "res": 2}) == {
            "template": "MNI152",
            "resolution": 2,
        }

    def test_from_to_aliases_rewrite_with_underscore(self):
        # `from` is a Python keyword so we accept it as a string.
        out = normalise(
            {"from": "MNI152NLin6Asym", "to": "MNI152NLin2009cAsym"},
            context="transform",
        )
        assert out == {
            "from_template": "MNI152NLin6Asym",
            "to_template": "MNI152NLin2009cAsym",
        }

    def test_none_values_dropped(self):
        assert normalise(
            {"template": "fsLR", "hemi": None, "density": None}
        ) == {"template": "fsLR"}

    def test_unknown_entity_raises(self):
        with pytest.raises(ValueError) as exc:
            normalise({"frobnicate": 1})
        msg = str(exc.value)
        assert "Unknown entity" in msg
        assert "frobnicate" in msg
        # Pointer to the canonical list.
        assert "canonical entities" in msg.lower()


# ---------------------------------------------------------------------------
# Context-sensitive aliases
# ---------------------------------------------------------------------------


class TestContextAliases:
    def test_space_rewrites_to_template_in_template_context(self):
        assert normalise(
            {"space": "fsLR", "den": "32k"}, context="template",
        ) == {"template": "fsLR", "density": "32k"}

    def test_space_rewrites_in_atlas_context(self):
        assert normalise(
            {"space": "fsLR", "atlas": "Schaefer2018"},
            context="atlas",
        ) == {"template": "fsLR", "atlas": "Schaefer2018"}

    def test_space_kept_in_surface_context(self):
        # Surface context preserves ``space=`` as a separate
        # filename entity (used by templateflow to distinguish
        # bare vs registered spheres, e.g.
        # ``tpl-fsaverage_space-fsLR_..._sphere.surf.gii``).
        # The neuromaps shorthand "space= means template=" no
        # longer applies here — callers must say ``template=``
        # explicitly in surface queries.
        assert normalise(
            {"template": "fsLR", "space": "fsaverage", "hemi": "L"},
            context="surface",
        ) == {"template": "fsLR", "space": "fsaverage", "hemi": "L"}

    def test_space_kept_in_annotation_context(self):
        # neuromaps uses ``space`` as the annotation's template
        # namespace; canonical entities keep it distinct.
        assert normalise(
            {"source": "abagen", "space": "fsaverage", "den": "10k"},
            context="annotation",
        ) == {
            "source": "abagen",
            "space": "fsaverage",
            "density": "10k",
        }

    def test_space_kept_in_transform_context(self):
        assert normalise(
            {"space": "fsLR", "from_template": "MNI152NLin6Asym"},
            context="transform",
        ) == {
            "space": "fsLR",
            "from_template": "MNI152NLin6Asym",
        }


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


class TestValidate:
    def test_template_query_requires_template(self):
        with pytest.raises(ValueError) as exc:
            validate_query({"hemi": "L"}, fetch_type="template")
        assert "template" in str(exc.value)

    def test_surface_query_requires_template_and_hemi(self):
        with pytest.raises(ValueError) as exc:
            validate_query({"template": "fsLR"}, fetch_type="surface")
        assert "hemi" in str(exc.value)

    def test_atlas_query_requires_template_and_atlas(self):
        with pytest.raises(ValueError) as exc:
            validate_query({"template": "fsLR"}, fetch_type="atlas")
        assert "atlas" in str(exc.value)

    def test_transform_query_requires_from_and_to(self):
        with pytest.raises(ValueError) as exc:
            validate_query({}, fetch_type="transform")
        msg = str(exc.value)
        assert "from_template" in msg or "to_template" in msg

    def test_annotation_query_has_no_required_entities(self):
        # All entities are optional for annotation queries.
        validate_query({}, fetch_type="annotation")  # must not raise

    def test_valid_template_query_passes(self):
        validate_query({"template": "fsLR"}, fetch_type="template")

    def test_invalid_hemi_raises(self):
        with pytest.raises(ValueError) as exc:
            validate_query(
                {"template": "fsLR", "hemi": "B"},
                fetch_type="template",
            )
        assert "hemi" in str(exc.value)

    def test_invalid_mode_raises(self):
        with pytest.raises(ValueError) as exc:
            validate_query(
                {
                    "from_template": "A",
                    "to_template": "B",
                    "mode": "magic",
                },
                fetch_type="transform",
            )
        assert "mode" in str(exc.value)

    def test_resolution_must_be_int_coerceable(self):
        with pytest.raises(ValueError) as exc:
            validate_query(
                {"template": "MNI152", "resolution": "not-an-int"},
                fetch_type="template",
            )
        assert "resolution" in str(exc.value)

    def test_resolution_int_passes(self):
        validate_query(
            {"template": "MNI152", "resolution": 2},
            fetch_type="template",
        )

    def test_resolution_string_int_passes(self):
        # templateflow sometimes uses "01" or "1" as the value.
        validate_query(
            {"template": "MNI152", "resolution": "1"},
            fetch_type="template",
        )

    def test_surface_extension_must_be_gifti(self):
        with pytest.raises(ValueError) as exc:
            validate_query(
                {
                    "template": "fsLR",
                    "hemi": "L",
                    "extension": ".nii.gz",
                },
                fetch_type="surface",
            )
        assert "GIfTI" in str(exc.value) or "gii" in str(exc.value)

    def test_surface_gifti_extensions_pass(self):
        for ext in (".surf.gii", ".func.gii", ".shape.gii", ".label.gii"):
            validate_query(
                {"template": "fsLR", "hemi": "L", "extension": ext},
                fetch_type="surface",
            )


# ---------------------------------------------------------------------------
# End-to-end normalise + validate
# ---------------------------------------------------------------------------


class TestRoundTrip:
    def test_neuromaps_idiom(self):
        # The neuromaps shorthand "space= means template=" still
        # works in the legacy template/atlas contexts. Surface
        # context, by contrast, preserves ``space=`` as the BIDS
        # filename entity (see ``test_space_kept_in_surface_context``).
        q = normalise(
            {"space": "fsLR", "den": "32k", "atlas": "Schaefer2018"},
            context="atlas",
        )
        validate_query(q, fetch_type="atlas")
        assert q == {
            "template": "fsLR",
            "density": "32k",
            "atlas": "Schaefer2018",
        }

    def test_templateflow_idiom(self):
        q = normalise(
            {"template": "fsLR", "density": "32k", "hemi": "L"},
            context="surface",
        )
        validate_query(q, fetch_type="surface")
        assert q == {"template": "fsLR", "density": "32k", "hemi": "L"}

    def test_annotation_idiom(self):
        q = normalise(
            {
                "source": "abagen",
                "desc": "genepc1",
                "space": "fsaverage",
                "den": "10k",
                "hemi": "L",
            },
            context="annotation",
        )
        validate_query(q, fetch_type="annotation")
        assert q == {
            "source": "abagen",
            "desc": "genepc1",
            "space": "fsaverage",
            "density": "10k",
            "hemi": "L",
        }

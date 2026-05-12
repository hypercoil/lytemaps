# -*- coding: utf-8 -*-
"""Tests for ``lytemaps.datasets.templateflow`` — the adapter.

Most tests use ``try_match``, which is offline (skel-only).
Tests that actually download from templateflow's S3 are marked
``@pytest.mark.network`` and skipped by default.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from lytemaps.datasets import templateflow as tf_backend


# ---------------------------------------------------------------------------
# Entity translation
# ---------------------------------------------------------------------------


class TestToTemplateFlowKwargs:
    def test_canonical_pass_through(self):
        out = tf_backend.to_templateflow_kwargs(
            {"template": "fsLR", "density": "32k", "hemi": "L"}
        )
        assert out == {
            "template": "fsLR",
            "density": "32k",
            "hemi": "L",
        }

    def test_drops_lytemaps_only_entities(self):
        # `source` and `tags` are neuromaps-only; templateflow
        # doesn't know about them.
        out = tf_backend.to_templateflow_kwargs(
            {
                "template": "fsLR",
                "source": "abagen",
                "tags": ("genetics",),
            }
        )
        assert out == {"template": "fsLR"}

    def test_translates_from_to_underscore(self):
        out = tf_backend.to_templateflow_kwargs(
            {
                "from_template": "MNI152NLin6Asym",
                "to_template": "MNI152NLin2009cAsym",
                "mode": "image",
            }
        )
        assert out == {
            "from": "MNI152NLin6Asym",
            "to": "MNI152NLin2009cAsym",
            "mode": "image",
        }


# ---------------------------------------------------------------------------
# try_match — offline skel queries
# ---------------------------------------------------------------------------


class TestTryMatch:
    def test_match_known_surface(self):
        result = tf_backend.try_match(
            {
                "template": "fsLR",
                "density": "32k",
                "hemi": "L",
                "suffix": "midthickness",
                "extension": ".surf.gii",
            }
        )
        assert result.found is True
        assert len(result.paths) == 1
        # The matched path looks templateflow-shaped.
        assert "tpl-fsLR" in str(result.paths[0])

    def test_no_match_for_civet(self):
        # CIVET is genuinely absent from templateflow.
        result = tf_backend.try_match(
            {"template": "civet", "density": "41k", "hemi": "L"}
        )
        assert result.found is False
        assert result.paths == ()

    def test_no_match_for_annotation_query(self):
        # Annotation queries carry `source=`; the adapter should
        # short-circuit to "not found".
        result = tf_backend.try_match(
            {"source": "abagen", "desc": "genepc1"}
        )
        assert result.found is False

    def test_empty_query_does_not_match(self):
        # Querying with no entities would match everything; we
        # short-circuit to "not found".
        result = tf_backend.try_match({})
        assert result.found is False

    def test_match_macaque_surface(self):
        result = tf_backend.try_match(
            {
                "template": "NMT31Sym",
                "hemi": "L",
                "suffix": "midthickness",
                "extension": ".surf.gii",
            }
        )
        # NMT31Sym ships macaque cortical surfaces — should
        # match at least one file (the plain midthickness or
        # the desc-inf300 variant).
        assert result.found is True
        assert len(result.paths) >= 1


# ---------------------------------------------------------------------------
# fetch — downloads from templateflow's S3
# ---------------------------------------------------------------------------


class TestFetch:
    @pytest.mark.network
    def test_fetch_surface_returns_real_path(self):
        paths = tf_backend.fetch(
            {
                "template": "fsLR",
                "density": "32k",
                "hemi": "L",
                "suffix": "midthickness",
                "extension": ".surf.gii",
            }
        )
        assert isinstance(paths, list)
        assert len(paths) == 1
        assert paths[0].exists()
        assert paths[0].stat().st_size > 0

    def test_fetch_raises_on_empty_query(self):
        with pytest.raises(FileNotFoundError):
            tf_backend.fetch({"source": "abagen"})


# ---------------------------------------------------------------------------
# Catalog introspection
# ---------------------------------------------------------------------------


class TestCatalog:
    def test_available_templates(self):
        templates = tf_backend.available_templates()
        # The 30-template skel ships at least these canonical
        # human templates.
        assert "fsLR" in templates
        assert "fsaverage" in templates
        assert "MNI152NLin2009cAsym" in templates
        assert "NMT31Sym" in templates  # macaque

    def test_available_templates_macaque_filter(self):
        templates = tf_backend.available_templates(species="macaque")
        assert "NMT31Sym" in templates

    def test_available_templates_human_filter_excludes_macaque(self):
        templates = tf_backend.available_templates(species="human")
        # Returns Homo sapiens templates; NMT31Sym should not appear.
        assert "fsLR" in templates
        assert "NMT31Sym" not in templates

    def test_available_atlases_for_nmt31sym(self):
        # NMT31Sym ships CHARM, SARM, D99. (fsLR itself has no
        # atlas-tagged files in templateflow.)
        atlases = tf_backend.available_atlases(template="NMT31Sym")
        assert isinstance(atlases, list)
        assert "CHARM" in atlases
        assert "SARM" in atlases

    def test_get_metadata_fslr(self):
        md = tf_backend.get_metadata("fsLR")
        assert md["Identifier"] == "fsLR"
        assert md.get("Species", "").lower() in {
            "human", "homo sapiens",
        }

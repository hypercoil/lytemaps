# -*- coding: utf-8 -*-
"""Tests for the unified fetcher in ``lytemaps.datasets.fetch``."""
from __future__ import annotations

from pathlib import Path

import pytest

from lytemaps.datasets import (
    available_atlases,
    available_templates,
    fetch_surface,
    fetch_template,
    fetch_transform,
    template_citations,
    template_description,
)
from lytemaps.datasets.fetch import fetch
from lytemaps.types import SurfaceSpec, TemplateSpec, TransformSpec


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------


class TestCatalog:
    def test_available_templates_includes_civet(self):
        # CIVET is the one OSF-only template; the unified
        # catalog should still surface it alongside templateflow's.
        out = available_templates()
        assert "civet" in out
        assert "fsLR" in out
        assert "NMT31Sym" in out

    def test_available_templates_filter_excludes_civet_for_macaque(self):
        out = available_templates(species="macaque")
        assert "civet" not in out
        assert "NMT31Sym" in out

    def test_available_atlases_for_nmt31sym_non_empty(self):
        # NMT31Sym ships CHARM/SARM/D99 atlases.
        atlases = available_atlases(template="NMT31Sym")
        assert isinstance(atlases, list)
        assert "CHARM" in atlases

    def test_template_description_for_fslr(self):
        d = template_description("fsLR")
        assert d["Identifier"] == "fsLR"

    def test_template_citations_for_fslr(self):
        cites = template_citations("fsLR")
        assert isinstance(cites, tuple)
        assert len(cites) > 0
        # The fsLR descriptor cites the Van Essen 2012 DOI.
        assert any("10.1093/cercor/bhr291" in c for c in cites)


# ---------------------------------------------------------------------------
# fetch_surface — the canonical hyve entry point
# ---------------------------------------------------------------------------


class TestFetchSurface:
    @pytest.mark.network
    def test_fslr_l_midthickness(self):
        p = fetch_surface(template="fsLR", density="32k", hemi="L")
        assert isinstance(p, Path)
        assert p.exists()
        assert p.name.endswith("_midthickness.surf.gii")

    @pytest.mark.network
    def test_fslr_l_inflated(self):
        # NB: templateflow's fsLR ships midthickness / inflated /
        # veryinflated / sphere / flat — but not pial. (Pial is
        # subject-specific in HCP and isn't a Conte69 template.)
        out = fetch_surface(
            template="fsLR", density="32k", hemi="L",
            suffix="inflated",
        )
        paths = out if isinstance(out, list) else [out]
        assert all(isinstance(p, Path) for p in paths)
        assert all("inflated" in p.name for p in paths)

    @pytest.mark.network
    def test_macaque_midthickness(self):
        # New multi-species capability that wasn't in v0.0.3.
        # NMT31Sym ships a plain midthickness and a desc-inf300
        # variant — without `desc=`, multiple files match, so
        # the fetcher returns a list.
        out = fetch_surface(
            template="NMT31Sym", hemi="L", suffix="midthickness",
        )
        assert isinstance(out, (Path, list))
        if isinstance(out, list):
            assert all(p.exists() for p in out)
            assert all("NMT31Sym" in p.name for p in out)
        else:
            assert out.exists()

    @pytest.mark.network
    def test_as_spec_returns_surface_spec(self):
        s = fetch_surface(
            template="fsLR", density="32k", hemi="L", as_spec=True,
        )
        assert isinstance(s, SurfaceSpec)
        assert s.template == "fsLR"
        assert s.hemi == "L"
        assert s.density == "32k"
        assert s.suffix == "midthickness"
        assert s.source == "templateflow"

    def test_validation_rejects_missing_hemi(self):
        with pytest.raises(ValueError):
            fetch_surface(template="fsLR", density="32k")

    def test_validation_rejects_invalid_hemi(self):
        with pytest.raises(ValueError):
            fetch_surface(template="fsLR", density="32k", hemi="B")


# ---------------------------------------------------------------------------
# fetch_template — generic template fetch
# ---------------------------------------------------------------------------


class TestFetchTemplate:
    @pytest.mark.network
    def test_fetch_mni152_t1w(self):
        out = fetch_template(
            template="MNI152NLin2009cAsym",
            suffix="T1w",
            resolution=1,
        )
        paths = out if isinstance(out, list) else [out]
        assert all(isinstance(p, Path) and p.exists() for p in paths)
        assert all(p.name.endswith(".nii.gz") for p in paths)

    @pytest.mark.network
    def test_fetch_template_as_spec(self):
        out = fetch_template(
            template="MNI152NLin2009cAsym",
            suffix="T1w",
            resolution=1,
            as_spec=True,
        )
        # Multiple T1w files at res-1 may match (e.g., desc-brain
        # variants); take whichever specs we get and confirm
        # the entity tuple is correct.
        specs = out if isinstance(out, list) else [out]
        assert all(isinstance(s, TemplateSpec) for s in specs)
        for s in specs:
            assert s.template == "MNI152NLin2009cAsym"
            assert s.suffix == "T1w"
            assert s.resolution == 1
            assert s.source == "templateflow"


# ---------------------------------------------------------------------------
# fetch_transform — templateflow xfm files
# ---------------------------------------------------------------------------


class TestFetchTransform:
    @pytest.mark.network
    def test_fetch_mni_to_mni_xfm(self):
        # A known templateflow transform pair.
        out = fetch_transform(
            from_template="MNI152NLin6Asym",
            to_template="MNI152NLin2009cAsym",
            mode="image",
        )
        # Single Path or list depending on file count.
        if isinstance(out, list):
            assert all(p.exists() for p in out)
        else:
            assert out.exists()

    def test_validation_requires_from_and_to(self):
        with pytest.raises(ValueError):
            fetch_transform(from_template="MNI152NLin6Asym",
                            to_template="")


# ---------------------------------------------------------------------------
# fetch_atlas — dispatching on call shape
# ---------------------------------------------------------------------------


class TestFetchAtlasDispatch:
    def test_keyword_shape_routes_to_unified(self):
        # We don't actually fetch (no network mark on this test);
        # we just verify the call doesn't raise the legacy-shape
        # error, and validation kicks in on missing entities.
        from lytemaps.datasets import fetch_atlas
        # template + atlas → unified path; missing other entities
        # is fine until the templateflow query runs.
        # Use try_match indirectly via the chain: this should
        # find no match (we don't supply enough entities to
        # disambiguate) and fall through to FileNotFoundError.
        with pytest.raises((FileNotFoundError, ValueError)):
            fetch_atlas(template="fsLR", atlas="DefinitelyNotAnAtlas")

    def test_positional_shape_emits_deprecation_warning(self):
        # Legacy: fetch_atlas('fsLR', '32k'). We don't want to
        # download (would hit OSF or templateflow legacy), so we
        # just verify the warning is emitted and the original
        # function is invoked.
        from lytemaps.datasets import fetch_atlas
        with pytest.warns(DeprecationWarning):
            try:
                fetch_atlas("not-a-real-atlas-name", "32k")
            except Exception:
                # OSF will likely raise — we just care about the
                # warning emission.
                pass

    def test_atlas_keyword_without_template_raises(self):
        from lytemaps.datasets import fetch_atlas
        with pytest.raises(TypeError):
            fetch_atlas()


# ---------------------------------------------------------------------------
# Unified fetch routing
# ---------------------------------------------------------------------------


class TestUnifiedFetchRouting:
    def test_civet_query_routes_to_mirror(self, monkeypatch):
        # CIVET isn't in templateflow, so a civet query resolves via
        # the Dataverse+Zenodo mirror (M5). Offline: the mirror index
        # matches; we monkeypatch the download so no network is hit and
        # assert the returned spec is tagged source='mirror'.
        from lytemaps.datasets import mirror as mirror_backend

        def _fake_fetch(query, *, verbose=1):
            return [Path("/tmp/tpl-civet_den-41k_hemi-L_white.surf.gii")]

        monkeypatch.setattr(mirror_backend, "fetch", _fake_fetch)
        spec = fetch(
            {"template": "civet", "density": "41k", "hemi": "L",
             "suffix": "white"},
            context="surface",
            as_spec=True,
        )
        spec = spec[0] if isinstance(spec, list) else spec
        assert spec.source == "mirror"

    def test_unknown_query_names_all_backends(self):
        # Neither templateflow nor the mirror indexes this; the error
        # names both hosts tried.
        with pytest.raises(FileNotFoundError) as exc:
            fetch(
                {"template": "nonexistent", "density": "99k", "hemi": "L"},
                context="surface",
            )
        msg = str(exc.value).lower()
        assert "templateflow" in msg and "zenodo" in msg

    def test_templateflow_precedence_no_mirror_traffic(self, monkeypatch):
        # While templateflow is reachable, an fsLR query resolves there
        # and never touches the mirror (G2 precedence).
        from lytemaps.datasets import mirror as mirror_backend

        def _boom(*a, **k):  # a mirror fetch here would be a bug
            raise AssertionError("mirror must not be hit for fsLR")

        monkeypatch.setattr(mirror_backend, "fetch", _boom)
        spec = fetch(
            {"template": "fsLR", "density": "32k", "hemi": "L",
             "suffix": "midthickness"},
            context="surface",
            as_spec=True,
        )
        spec = spec[0] if isinstance(spec, list) else spec
        assert spec.source == "templateflow"

    def test_fetch_time_fallback_to_mirror(self, monkeypatch):
        # A templateflow *fetch* failure (not an index miss) drops
        # through to the mirror, which serves the same fsLR space with
        # source='mirror' (§7.2 fetch-time fallback).
        from lytemaps.datasets import mirror as mirror_backend
        from lytemaps.datasets import templateflow as tf_backend

        def _tf_boom(query):
            raise RuntimeError("simulated templateflow S3 outage")

        def _mirror_fetch(query, *, verbose=1):
            return [Path("/tmp/tpl-fsLR_den-32k_hemi-L_midthickness.surf.gii")]

        monkeypatch.setattr(tf_backend, "fetch", _tf_boom)
        monkeypatch.setattr(mirror_backend, "fetch", _mirror_fetch)
        spec = fetch(
            {"template": "fsLR", "density": "32k", "hemi": "L",
             "suffix": "midthickness"},
            context="surface",
            as_spec=True,
            verbose=0,
        )
        spec = spec[0] if isinstance(spec, list) else spec
        assert spec.source == "mirror"


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------


class TestPublicSurface:
    def test_imports_at_dataset_namespace(self):
        from lytemaps import datasets
        for name in (
            "fetch_template",
            "fetch_surface",
            "fetch_transform",
            "fetch_atlas",
            "available_templates",
            "available_atlases",
            "template_description",
            "template_citations",
        ):
            assert hasattr(datasets, name), f"missing: {name}"

    def test_legacy_fetch_fsaverage_still_imports(self):
        # Back-compat: the legacy public surface is preserved.
        from lytemaps.datasets import (
            fetch_civet,
            fetch_fsaverage,
            fetch_fslr,
            fetch_mni152,
            fetch_annotation,
            available_annotations,
        )


# ---------------------------------------------------------------------------
# Hypercoil RGBA colormaps (per-vertex RGBA over fsLR / fsaverage)
# ---------------------------------------------------------------------------


class TestHypercoilColormaps:
    """The OSF-hosted per-vertex RGBA colormaps shipped under
    ``source='hypercoil'`` with ``tags=['colormap']``.

    These aren't traditional brain annotations — they're vertex-
    level RGBA palettes that downstream tools project onto
    arbitrary parcellations. Registered under the ``annotations``
    namespace because that's the existing OSF-fetch surface.
    """

    def test_registered_for_both_templates(self):
        from lytemaps.datasets import available_annotations
        keys = list(available_annotations(source="hypercoil"))
        # 2 desc × 2 space = 4 keys (hemis collapse in the key tuple).
        assert len(keys) == 4
        spaces = {k[2] for k in keys}
        descs = {k[1] for k in keys}
        assert spaces == {"fsLR", "fsaverage"}
        assert descs == {"modal", "network"}

    def test_filtering_by_desc(self):
        from lytemaps.datasets import available_annotations
        modal = list(available_annotations(source="hypercoil", desc="modal"))
        network = list(available_annotations(source="hypercoil", desc="network"))
        assert len(modal) == 2  # one per template
        assert len(network) == 2

    @pytest.mark.xfail(
        reason="hypercoil lost its 'colormap' tag in the migration "
        "corpus (provenance/hypercoil.json had Tags:null). Root cause "
        "fixed in the provenance template; the shipped/deposited "
        "annotations.json still needs an M2 re-stage + annotations "
        "shard-0 re-deposit to restore it.",
        strict=False,
    )
    def test_filtering_by_tag(self):
        # Every hypercoil entry carries the 'colormap' tag.
        from lytemaps.datasets import available_annotations
        cmaps = list(available_annotations(tags="colormap"))
        # Future-proof against more colormap sources: at least
        # the 4 we just registered.
        assert len(cmaps) >= 4

    @pytest.mark.network
    def test_fetch_one_returns_local_path(self, tmp_path):
        from lytemaps.datasets import fetch_annotation
        p = fetch_annotation(
            source="hypercoil", desc="modal",
            space="fsLR", hemi="L",
            verbose=0,
        )
        # Returned path exists on disk and is a .gii.
        import os
        assert os.path.exists(p)
        assert str(p).endswith(".gii")

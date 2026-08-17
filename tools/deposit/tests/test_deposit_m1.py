# -*- coding: utf-8 -*-
"""
Offline tests for the M1 deposit tooling (no network, no credentials).

Covers the pure-local surface: CLI wiring, the dual-hash checksum
(determinism + pooch round-trip), the descriptor schema validator,
provenance-template loading, the DOI ledger, and the stage filename
self-check. The auth-gated push/mirror/verify live paths are exercised
only via their ``--dry-run`` call plans (no host contact).

Run:  .venv/bin/python -m pytest tools/deposit/tests
"""

from __future__ import annotations

import json

import pytest

from tools.deposit import (
    checksum,
    common,
    mirror_zenodo,
    push_dataverse,
    stage,
)
from tools.deposit.__main__ import build_parser

SOURCES = (
    "suitpy",
    "civet",
    "enigma",
    "hcp",
    "neuromaps-osf",
    "hypercoil",
    "regfusion",
)


# --------------------------------------------------------------------------- #
# CLI wiring                                                                  #
# --------------------------------------------------------------------------- #

def test_all_five_subcommands_dispatch():
    parser = build_parser()
    ns = parser.parse_args(
        ["stage", "--source", ".", "--dataset", "tpl-SUIT"]
    )
    assert callable(ns.func)
    for cmd in ("checksum", "verify"):
        ns = parser.parse_args([cmd, "--dataset", "tpl-SUIT"])
        assert callable(ns.func)
    for cmd in ("push-dataverse", "mirror-zenodo"):
        ns = parser.parse_args([cmd, "--dataset", "tpl-SUIT", "--dry-run"])
        assert callable(ns.func)


# --------------------------------------------------------------------------- #
# checksum: determinism + pooch round-trip                                    #
# --------------------------------------------------------------------------- #

def _stage_fake_dataset(root):
    (root / "sub").mkdir(parents=True)
    (root / "a.surf.gii").write_bytes(b"alpha")
    (root / "sub" / "b.func.gii").write_bytes(b"bravo")


def test_checksum_is_deterministic(tmp_path):
    _stage_fake_dataset(tmp_path)
    rows1 = checksum.collect_rows(tmp_path)
    rows2 = checksum.collect_rows(tmp_path)
    assert rows1 == rows2
    assert {r["relpath"] for r in rows1} == {"a.surf.gii", "sub/b.func.gii"}


def test_registry_round_trips_through_pooch(tmp_path):
    _stage_fake_dataset(tmp_path)
    rows = checksum.collect_rows(tmp_path)
    reg = tmp_path / "registry.partial.txt"
    common.write_registry(reg, rows)

    pooch = pytest.importorskip("pooch")
    loader = pooch.create(path=tmp_path, base_url="", registry=None)
    loader.load_registry(str(reg))
    assert set(loader.registry) == {"a.surf.gii", "sub/b.func.gii"}
    for r in rows:
        assert loader.registry[r["relpath"]] == f"sha256:{r['sha256']}"


def test_checksum_excludes_its_own_sidecars(tmp_path):
    _stage_fake_dataset(tmp_path)
    (tmp_path / "registry.partial.txt").write_text("stale\n")
    (tmp_path / "mirror_index.partial.json").write_text("{}\n")
    rows = checksum.collect_rows(tmp_path)
    assert {r["relpath"] for r in rows} == {"a.surf.gii", "sub/b.func.gii"}


def test_mirror_index_carries_md5_and_sha256(tmp_path):
    _stage_fake_dataset(tmp_path)
    rows = checksum.collect_rows(tmp_path)
    idx = tmp_path / "mirror_index.partial.json"
    common.write_mirror_index(idx, "tpl-X", rows)
    doc = json.loads(idx.read_text())
    assert doc["dataset"] == "tpl-X"
    assert all(len(f["md5"]) == 32 and len(f["sha256"]) == 64
               for f in doc["files"])


# --------------------------------------------------------------------------- #
# descriptor schema validator                                                 #
# --------------------------------------------------------------------------- #

def test_stub_descriptor_fails_validation():
    stub = {
        "Authors": [],
        "License": None,
        "LicenseFile": "LICENSE",
        "SourceRepository": None,
        "SourceCommit": None,
    }
    problems = common.validate_descriptor(stub)
    assert any("Authors" in p for p in problems)
    assert any("License" in p for p in problems)
    assert any("SourceCommit" in p for p in problems)


def test_complete_descriptor_passes():
    good = {
        "Authors": ["Doe J"],
        "License": "CC-BY-4.0",
        "LicenseFile": "LICENSE",
        "SourceRepository": "https://example.org/repo",
        "SourceCommit": "deadbeef",
    }
    assert common.validate_descriptor(good) == []


def test_requires_acceptance_needs_data_use_terms():
    d = {
        "Authors": ["Doe J"],
        "License": "HCP",
        "LicenseFile": "LICENSE",
        "SourceRepository": "https://example.org/repo",
        "SourceCommit": "deadbeef",
        "RequiresAcceptance": True,
        "DataUseTerms": None,
    }
    assert any("DataUseTerms" in p for p in common.validate_descriptor(d))


# --------------------------------------------------------------------------- #
# provenance templates                                                        #
# --------------------------------------------------------------------------- #

def test_every_provenance_template_loads_with_required_keys():
    for src in SOURCES:
        prov = common.load_provenance(src)
        for key in common.PROVENANCE_KEYS:
            assert key in prov, f"{src} missing {key}"


def test_hcp_lineage_templates_require_acceptance():
    # Only the HCP mesh geometry is acceptance-gated (§6.3). ENIGMA's
    # net-new subcortex is BSD-3 and ungated; its HCP-derived conte69
    # redundancy stages into the already-gated tpl-fsLR (M2 correction).
    for src in ("hcp",):
        prov = common.load_provenance(src)
        assert prov["RequiresAcceptance"] is True
        assert prov["DataUseTerms"]  # non-empty placeholder


def test_non_hcp_templates_do_not_require_acceptance():
    for src in ("suitpy", "civet", "neuromaps-osf", "hypercoil",
                "regfusion", "enigma", "hippunfold"):
        prov = common.load_provenance(src)
        assert prov["RequiresAcceptance"] is False


# --------------------------------------------------------------------------- #
# DOI ledger                                                                  #
# --------------------------------------------------------------------------- #

def test_committed_ledger_is_well_formed():
    # Starts empty (scaffold) and gains real entries as M3 deposits publish —
    # assert the shape, not emptiness (the ledger is committed on purpose:
    # DOIs are public identifiers that ship with the package).
    doc = json.loads(common.DOIS_PATH.read_text())
    assert "_schema" in doc
    assert isinstance(doc.get("datasets"), dict)


def test_record_doi_round_trips(tmp_path, monkeypatch):
    ledger = tmp_path / "dois.json"
    monkeypatch.setattr(common, "DOIS_PATH", ledger)
    common.record_doi("tpl-SUIT", dataverse_doi="10.7910/DVN/AAA")
    common.record_doi("tpl-SUIT", zenodo_doi="10.5281/zenodo.111")
    entry = common.load_dois()["tpl-SUIT"]
    assert entry["dataverse_doi"] == "10.7910/DVN/AAA"
    assert entry["zenodo_doi"] == "10.5281/zenodo.111"  # merge, not clobber


# --------------------------------------------------------------------------- #
# stage: filename self-check (defers vocabulary to the shipped parser)        #
# --------------------------------------------------------------------------- #

def test_parse_bids_filename_splits_entities_and_suffix():
    ent = stage.parse_bids_filename(
        "source-x_desc-y_space-fsaverage_den-41k_hemi-L_pial.surf.gii"
    )
    assert ent["source"] == "x"
    assert ent["den"] == "41k"
    assert ent["hemi"] == "L"
    assert ent["suffix"] == "pial"
    assert ent["extension"] == ".surf.gii"


def test_self_check_accepts_canonical_filename():
    stage.self_check_filename(
        "tpl-fsLR_den-32k_hemi-R_desc-MSMAll_midthickness.surf.gii"
    )


def test_self_check_rejects_unknown_entity():
    with pytest.raises(ValueError):
        stage.self_check_filename("bogus-1_thing-2_pial.surf.gii")


def test_build_descriptor_summarises_den_and_space():
    prov = common.load_provenance("suitpy")
    desc = stage.build_descriptor(
        prov,
        "tpl-SUIT",
        [
            "tpl-SUIT_den-32k_hemi-L_pial.surf.gii",
            "tpl-SUIT_den-32k_hemi-R_space-SUIT_pial.surf.gii",
        ],
    )
    assert set(desc["den"]) == {"32k"}
    assert set(desc["space"]) == {"SUIT"}
    assert desc["Identifier"] == "tpl-SUIT"


# --------------------------------------------------------------------------- #
# auth-gated commands: dry-run plans, and refusal without a token             #
# --------------------------------------------------------------------------- #

def _stage_min_dataset(root):
    root.mkdir(parents=True)
    (root / "template_description.json").write_text("{}\n")
    (root / "tpl-SUIT_den-32k_hemi-L_pial.surf.gii").write_bytes(b"x")


def test_push_dataverse_dry_run_plans_without_token(tmp_path, monkeypatch,
                                                    capsys):
    ds = tmp_path / "tpl-SUIT"
    _stage_min_dataset(ds)
    monkeypatch.delenv("DATAVERSE_TOKEN", raising=False)
    args = _ns(dataset="tpl-SUIT", staging_dir=str(tmp_path), dry_run=True)
    assert push_dataverse.run(args) == 0
    assert "publish" in capsys.readouterr().out


def test_push_dataverse_refuses_live_without_token(tmp_path, monkeypatch):
    ds = tmp_path / "tpl-SUIT"
    _stage_min_dataset(ds)
    monkeypatch.delenv("DATAVERSE_TOKEN", raising=False)
    args = _ns(dataset="tpl-SUIT", staging_dir=str(tmp_path), dry_run=False)
    assert push_dataverse.run(args) == 2  # refuses to mutate without a token


def test_mirror_zenodo_refuses_live_without_token(tmp_path, monkeypatch):
    ds = tmp_path / "tpl-SUIT"
    _stage_min_dataset(ds)
    monkeypatch.delenv("ZENODO_TOKEN", raising=False)
    args = _ns(dataset="tpl-SUIT", staging_dir=str(tmp_path), dry_run=False)
    assert mirror_zenodo.run(args) == 2


class _ns:
    def __init__(self, **kw):
        self.__dict__.update(kw)

# -*- coding: utf-8 -*-
"""
Offline tests for the M2 staging engine (no network, no snapshot needed).

Exercises the pure-logic surface with synthetic fixtures: the per-dataset
rename maps (SUITPy / HippUnfold / hcp-utils), the §6.4 duplicate-format
drop, the dataset-level acceptance override, and the corpus generators
(annotations.json aggregation, DEDUP_REPORT reconciliation, and the unified
annotation-source provenance stubs). The nibabel-dependent ENIGMA fsaverage
density mapping is covered by the full run_m2 integration pass.

Run:  .venv/bin/python -m pytest tools/deposit/tests
"""

from __future__ import annotations

import json
import types

from tools.deposit import (
    common,
    corpus,
    mirror_zenodo,
    push_dataverse,
    stage,
    stagers,
)


def _touch(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


# --------------------------------------------------------------------------- #
# stagers: rename maps                                                        #
# --------------------------------------------------------------------------- #

def test_suit_renames_and_drops(tmp_path):
    src = tmp_path / "surfaces"
    for f in ("PIAL_SUIT", "PIAL_SPM", "PIAL_FSL", "PIAL_MNISymC",
              "WHITE_SUIT", "WHITE_SPM", "WHITE_FSL", "WHITE_MNISymC",
              "FLAT"):
        _touch(src / f"{f}.surf.gii")
    for extra in ("SUIT.shape.gii", "borders.txt"):
        _touch(src / extra)
    root = tmp_path / "tpl-SUIT"
    res = stagers.stage_suit(src, root)
    staged = {s.relpath for s in res.staged}
    assert "tpl-SUIT_space-MNISymC_white.surf.gii" in staged
    assert "tpl-SUIT_desc-suitpy_flat.surf.gii" in staged  # FLAT = R
    assert sum(1 for s in res.staged if s.cls == "N") == 8
    assert any("shape.gii" in d.source for d in res.dropped)
    # every staged name parses through the shipped vocabulary
    for s in res.staged:
        stage.self_check_filename(s.relpath)


def test_hippunfold_rename_and_orig_drop(tmp_path):
    src = tmp_path / "surfaces"
    names = [
        "tpl-avg_space-canonical_den-0p5mm_label-hipp_midthickness.surf.gii",
        "tpl-avg_space-canonical_den-2mm_label-hipp_midthickness.surf.gii",
        "tpl-avg_space-canonical_den-2mm_label-dentate_midthickness.surf.gii",
        "tpl-avg_space-canonical_den-2mm_label-hipp_"
        "midthickness_orig.surf.gii",
    ]
    for n in names:
        _touch(src / n)
    res = stagers.stage_hippunfold(src, tmp_path / "tpl-hippunfold")
    staged = {s.relpath for s in res.staged}
    assert len(staged) == 3
    assert all(r.startswith("tpl-hippunfold_") for r in staged)
    assert any("_orig" in d.source for d in res.dropped)


def test_hcp_msmall_names_classes_and_dscalar_drop(tmp_path):
    src = tmp_path / "data"
    for h in ("L", "R"):
        for stem in ("pial_MSMAll", "white_MSMAll", "midthickness_MSMAll",
                     "inflated_MSMAll", "very_inflated_MSMAll", "sphere",
                     "flat"):
            _touch(src / f"S1200.{h}.{stem}.32k_fs_LR.surf.gii")
    _touch(src / "S1200.sulc_MSMAll.32k_fs_LR.dscalar.nii")
    res = stagers.stage_fslr_hcp(src, tmp_path / "tpl-fsLR")
    staged = {s.relpath: s.cls for s in res.staged}
    assert staged["tpl-fsLR_den-32k_hemi-L_desc-MSMAll_pial.surf.gii"] == "N"
    assert staged[
        "tpl-fsLR_den-32k_hemi-R_desc-MSMAll_veryinflated.surf.gii"] == "R"
    assert staged["tpl-fsLR_den-32k_hemi-L_desc-MSMAll_flat.surf.gii"] == "N"
    assert any("dscalar" in d.source for d in res.dropped)


def test_pick_gifti_prefers_surf_and_drops_plain(tmp_path):
    _touch(tmp_path / "fsa5_lh.surf.gii")
    _touch(tmp_path / "fsa5_lh.gii")
    keep, drops = stagers._pick_gifti(tmp_path, "fsa5_lh")
    assert keep.name == "fsa5_lh.surf.gii"
    assert [d.name for d in drops] == ["fsa5_lh.gii"]


# --------------------------------------------------------------------------- #
# dataset spec + descriptor override                                          #
# --------------------------------------------------------------------------- #

def test_fslr_gated_enigma_ungated():
    assert stagers.DATASETS["tpl-fsLR"].requires_acceptance is True
    assert stagers.DATASETS["tpl-ENIGMA"].requires_acceptance is False


def test_build_descriptor_acceptance_override():
    prov = common.load_provenance("neuromaps-osf")  # stub: RequiresAcc false
    desc = stage.build_descriptor(
        prov, "tpl-fsLR",
        ["tpl-fsLR_den-32k_hemi-L_desc-MSMAll_pial.surf.gii"],
        requires_acceptance=True,
    )
    assert desc["RequiresAcceptance"] is True


def test_fslr_inherits_hcp_data_use_terms():
    # tpl-fsLR is gated but described by permissive neuromaps-osf; it must
    # inherit the acceptance terms from its hcp acceptance-source template so
    # the descriptor validates.
    assert stagers.DATASETS["tpl-fsLR"].acceptance_provenance == "hcp"
    prov = common.load_provenance("neuromaps-osf")
    assert not prov.get("DataUseTerms")  # own provenance is permissive
    terms = common.load_provenance("hcp")["DataUseTerms"]
    desc = stage.build_descriptor(
        prov, "tpl-fsLR",
        ["tpl-fsLR_den-32k_hemi-L_desc-MSMAll_pial.surf.gii"],
        requires_acceptance=True,
        data_use_terms=terms,
    )
    assert desc["RequiresAcceptance"] is True
    assert desc["DataUseTerms"] == terms
    assert common.validate_descriptor(desc) == []


# --------------------------------------------------------------------------- #
# annotations deposit: descriptor + upload shape                              #
# --------------------------------------------------------------------------- #

def test_annotations_deposit_carries_descriptor():
    # The annotation corpus is a real deposit: it must emit a dataset-level
    # descriptor (umbrella metadata from its neuromaps-osf provenance) so the
    # auth-gated push/mirror path — which keys off template_description.json —
    # can upload it. Per-source detail travels in annotations.json alongside.
    spec = stagers.DATASETS["annotations"]
    assert spec.kind == "annotation"
    prov = common.load_provenance(spec.provenance)  # neuromaps-osf
    desc = stage.build_descriptor(
        prov, "annotations",
        ["source-abagen_desc-genepc1_space-fsaverage_den-10k_hemi-L_"
         "feature.func.gii"],
        requires_acceptance=spec.requires_acceptance,
    )
    assert desc["RequiresAcceptance"] is False
    assert common.validate_descriptor(desc) == []


def test_annotations_json_ships_but_is_not_a_source_file():
    # annotations.json must be uploaded with the deposit (absent from the
    # push/mirror non-payload sets) yet never treated as a BIDS source file by
    # the stage self-check or corpus scan (it is in stage._NON_PAYLOAD).
    assert "annotations.json" in stage._NON_PAYLOAD
    assert "annotations.json" not in push_dataverse._NON_PAYLOAD
    assert "annotations.json" not in mirror_zenodo._NON_PAYLOAD


def test_build_annotations_json_ignores_its_own_output(tmp_path):
    # A prior run's annotations.json sitting in the dataset dir must not be
    # parsed as a source file (it has no BIDS entities) — the scan skips it.
    ann = tmp_path / "staging" / "annotations"
    ann.mkdir(parents=True)
    f1 = ("source-abagen_desc-genepc1_space-fsaverage_den-10k_hemi-L_"
          "feature.func.gii")
    _touch(ann / f1)
    _touch(ann / "annotations.json", b"{}")  # would crash a BIDS parse
    doc = corpus.build_annotations_json(tmp_path / "staging")
    assert set(doc["sources"]) == {"abagen"}


# --------------------------------------------------------------------------- #
# mirror-zenodo: append-only, cap-bounded shard partition                     #
# --------------------------------------------------------------------------- #

def test_partition_caps_and_covers():
    rels = [f"f{i:03d}" for i in range(250)]
    shard_map, shards = mirror_zenodo._partition(rels, {})
    assigned = [r for v in shards.values() for r in v]
    assert sorted(assigned) == sorted(rels)      # every file, exactly once
    assert set(shard_map) == set(rels)
    assert all(len(v) <= mirror_zenodo._SHARD_CAP for v in shards.values())
    assert len(shards) == 3                       # ceil(250/95)


def test_partition_is_deterministic_regardless_of_order():
    rels = [f"src-{i}" for i in range(120)]
    a_map, _ = mirror_zenodo._partition(rels, {})
    b_map, _ = mirror_zenodo._partition(list(reversed(rels)), {})
    assert a_map == b_map                          # sorted assignment order


def test_partition_is_append_only_and_stable():
    first = [f"f{i:03d}" for i in range(mirror_zenodo._SHARD_CAP)]
    m1, s1 = mirror_zenodo._partition(first, {})
    assert set(s1) == {0} and len(s1[0]) == mirror_zenodo._SHARD_CAP
    more = first + [f"g{i:02d}" for i in range(10)]
    m2, s2 = mirror_zenodo._partition(more, m1)
    for r in first:
        assert m2[r] == 0                          # frozen: no file moved
    assert all(m2[g] == 1 for g in more if g.startswith("g"))
    assert len(s2[0]) == mirror_zenodo._SHARD_CAP and len(s2[1]) == 10


def test_partition_reserves_dropped_slots():
    rels = [f"f{i:03d}" for i in range(mirror_zenodo._SHARD_CAP)]
    m1, _ = mirror_zenodo._partition(rels, {})
    # A file dropped from the set keeps its reserved slot, so a NEW file opens
    # the next shard rather than reusing the gap (keeps shard 0 immutable).
    m2, s2 = mirror_zenodo._partition(rels[:-1] + ["new"], m1)
    assert m2["new"] == 1
    assert "new" in s2[1]


# --------------------------------------------------------------------------- #
# mirror-zenodo: skip-unchanged-shard guard                                   #
# --------------------------------------------------------------------------- #

_PUBLISHED = {"zenodo_concept_doi": "10.5281/zenodo.1", "zenodo_doi": "…2"}


def test_local_md5_map_reads_partial_index(tmp_path):
    root = tmp_path / "annotations"
    root.mkdir()
    (root / "mirror_index.partial.json").write_text(json.dumps({
        "files": [
            {"relpath": "a.gii", "md5": "aaa"},
            {"relpath": "b.gii", "md5": "bbb"},
        ]
    }))
    assert mirror_zenodo._local_md5_map(root) == {"a.gii": "aaa",
                                                  "b.gii": "bbb"}


def test_shard_unchanged_true_when_md5s_match(monkeypatch):
    monkeypatch.setattr(
        mirror_zenodo, "_published_md5s",
        lambda *a, **k: {"a.gii": "aaa", "b.gii": "bbb"},
    )
    local = {"a.gii": "aaa", "b.gii": "bbb"}
    assert mirror_zenodo._shard_unchanged(
        "s", "t", _PUBLISHED, ["a.gii", "b.gii"], local
    ) is True


def test_shard_unchanged_false_on_md5_mismatch(monkeypatch):
    monkeypatch.setattr(
        mirror_zenodo, "_published_md5s",
        lambda *a, **k: {"a.gii": "aaa", "b.gii": "DIFFERENT"},
    )
    local = {"a.gii": "aaa", "b.gii": "bbb"}
    assert mirror_zenodo._shard_unchanged(
        "s", "t", _PUBLISHED, ["a.gii", "b.gii"], local
    ) is False


def test_shard_unchanged_false_on_filename_set_diff(monkeypatch):
    # published has an extra file the local shard no longer wants
    monkeypatch.setattr(
        mirror_zenodo, "_published_md5s",
        lambda *a, **k: {"a.gii": "aaa", "b.gii": "bbb", "old.gii": "ccc"},
    )
    local = {"a.gii": "aaa", "b.gii": "bbb"}
    assert mirror_zenodo._shard_unchanged(
        "s", "t", _PUBLISHED, ["a.gii", "b.gii"], local
    ) is False


def test_shard_unchanged_false_when_nothing_published():
    # empty ``existing`` (first publish) -> never treat as unchanged
    assert mirror_zenodo._shard_unchanged(
        "s", "t", {}, ["a.gii"], {"a.gii": "aaa"}
    ) is False


def test_shard_unchanged_false_when_record_unreachable(monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("Zenodo 502")
    monkeypatch.setattr(mirror_zenodo, "_published_md5s", _boom)
    # an unverifiable record errs toward re-depositing, never skipping
    assert mirror_zenodo._shard_unchanged(
        "s", "t", _PUBLISHED, ["a.gii"], {"a.gii": "aaa"}
    ) is False


def test_published_md5s_strips_records_api_prefix(monkeypatch):
    monkeypatch.setattr(
        mirror_zenodo, "_resolve_deposition_id", lambda *a, **k: 42
    )
    monkeypatch.setattr(
        mirror_zenodo, "_api",
        lambda *a, **k: [
            {"filename": "a.gii", "checksum": "md5:aaa"},  # records shape
            {"filename": "b.gii", "checksum": "bbb"},      # deposit shape
        ],
    )
    assert mirror_zenodo._published_md5s("s", "t", _PUBLISHED) == {
        "a.gii": "aaa", "b.gii": "bbb"
    }


def test_execute_persists_trailing_skipped_shard(tmp_path, monkeypatch):
    # Regression: shard 0 re-deposits, shard 1 (the LAST) is skipped by the
    # unchanged-guard. The skip path only appends to ``records`` -- it does
    # not persist -- so without the post-loop persist the final dois.json
    # would drop shard 1 entirely (exactly what corrupted the live ledger).
    root = tmp_path / "annotations"
    root.mkdir()
    (root / "template_description.json").write_text("{}")

    prior0 = {"shard": 0, "zenodo_concept_doi": "c0",
              "zenodo_deposition_id": 1, "zenodo_doi": "d0"}
    prior1 = {"shard": 1, "zenodo_concept_doi": "c1",
              "zenodo_deposition_id": 2, "zenodo_doi": "d1"}
    existing = {"zenodo_shards": [prior0, prior1]}

    monkeypatch.setattr(
        mirror_zenodo, "_partition",
        lambda want, m: ({"a": 0, "b": 1}, {0: ["a"], 1: ["b"]}),
    )
    monkeypatch.setattr(mirror_zenodo, "_local_md5_map", lambda r: {})
    # only the trailing shard (1) is unchanged; shard 0 re-deposits
    monkeypatch.setattr(
        mirror_zenodo, "_shard_unchanged",
        lambda s, t, prior, rels, md5: prior.get("shard") == 1,
    )
    monkeypatch.setattr(
        mirror_zenodo, "_deposit_one",
        lambda *a, **k: {"zenodo_concept_doi": "c0",
                         "zenodo_deposition_id": 99, "zenodo_doi": "d0-new"},
    )

    persisted: dict = {}

    def _capture(dataset, **fields):
        # deep-copy: the real record_doi serialises to disk, so a later
        # ``records.append`` must NOT retroactively mutate a prior snapshot
        # (aliasing here would mask the very bug this test guards).
        persisted.update(json.loads(json.dumps(fields)))

    monkeypatch.setattr(common, "record_doi", _capture)

    args = types.SimpleNamespace(dataset="annotations")
    records = mirror_zenodo._execute("t", "s", root, existing, args)

    # both shards returned, shard 1 carried forward verbatim
    assert [r["shard"] for r in records] == [0, 1]
    assert records[1]["zenodo_doi"] == "d1"
    # and the LAST persisted state retains shard 1 -- the bug dropped it
    assert [s["shard"] for s in persisted["zenodo_shards"]] == [0, 1]


# --------------------------------------------------------------------------- #
# corpus: annotations.json aggregation                                        #
# --------------------------------------------------------------------------- #

def test_annotations_json_groups_by_source(tmp_path, monkeypatch):
    prov_dir = tmp_path / "prov"
    prov_dir.mkdir()
    (prov_dir / "abagen.json").write_text(json.dumps({
        "Authors": ["A"], "License": "CC0", "LicenseFile": "LICENSE",
        "ReferencesAndLinks": [], "SourceRepository": None,
        "SourceCommit": None, "RequiresAcceptance": False,
        "DataUseTerms": None, "Name": "abagen", "Tags": ["genetics"],
        "Comments": None, "Demographics": None,
    }))
    monkeypatch.setattr(common, "PROVENANCE_DIR", prov_dir)

    ann = tmp_path / "staging" / "annotations"
    ann.mkdir(parents=True)
    f1 = ("source-abagen_desc-genepc1_space-fsaverage_den-10k_hemi-L_"
          "feature.func.gii")
    f2 = "source-hypercoil_desc-modal_space-fsLR_den-32k_hemi-R_rgba.gii"
    _touch(ann / f1)
    _touch(ann / f2)
    (ann / "mirror_index.partial.json").write_text(json.dumps({
        "dataset": "annotations",
        "files": [{"relpath": f1, "bytes": 1, "md5": "m", "sha256": "abc"},
                  {"relpath": f2, "bytes": 1, "md5": "m", "sha256": "def"}],
    }))

    doc = corpus.build_annotations_json(tmp_path / "staging")
    assert set(doc["sources"]) == {"abagen", "hypercoil"}
    ab = doc["sources"]["abagen"]
    assert ab["Tags"] == ["genetics"]
    assert ab["files"][0]["sha256"] == "abc"
    assert ab["files"][0]["format"] == "surface"


# --------------------------------------------------------------------------- #
# corpus: dedup report + unified provenance generation                        #
# --------------------------------------------------------------------------- #

def test_dedup_report_reconciles(tmp_path):
    ds = tmp_path / "tpl-X"
    ds.mkdir()
    (ds / stage.STAGELOG).write_text(json.dumps({
        "dataset": "tpl-X",
        "passes": {"p": {
            "staged": [
                {"relpath": "a", "source": "s/a", "class": "N", "note": ""},
                {"relpath": "b", "source": "s/b", "class": "R",
                 "note": "inferred"},
            ],
            "dropped": [{"source": "s/c", "reason": "dup"}],
        }},
    }))
    report = corpus.build_dedup_report(tmp_path)
    assert "2 staged + 1 dropped = 3 source files classified" in report
    assert "Flags" in report and "inferred" in report


def test_gen_annotation_provenance_stubs(tmp_path):
    prov_dir = tmp_path / "prov"
    prov_dir.mkdir()
    (prov_dir / "hypercoil.json").write_text("{}")  # pre-existing, must skip
    written, skipped = corpus.gen_annotation_provenance(prov_dir)
    assert "hypercoil" in skipped
    assert "abagen" in written
    sample = json.loads((prov_dir / "abagen.json").read_text())
    for key in common.PROVENANCE_KEYS:
        assert key in sample
    assert sample["_kind"] == "annotation-source"
    assert sample["RequiresAcceptance"] is False

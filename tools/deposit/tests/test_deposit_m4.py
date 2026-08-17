# -*- coding: utf-8 -*-
"""
Offline tests for M4 — the in-package index builder (no network, no creds).

Exercises the pure builders (entity canonicalisation, the pooch-native
registry, the entity->path mirror index, the host projection) and a full
``run()`` against a synthetic staging tree + a monkeypatched DOI ledger:
the four shipped artefacts land, ``osf.json`` retires, the registry loads
through pooch, a ``try_match``-shaped query resolves offline, every file
resolves to a DOI (per-shard for the sharded deposit), and a re-run is
byte-identical (generated, never hand-edited).

Run:  .venv/bin/python -m pytest tools/deposit/tests
"""

from __future__ import annotations

import json

import pytest

from tools.deposit import build_package_index as bpi
from tools.deposit import common


def _touch(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


class _ns:
    def __init__(self, **kw):
        self.__dict__.update(kw)


# --------------------------------------------------------------------------- #
# entity extraction                                                           #
# --------------------------------------------------------------------------- #

def test_entities_canonicalise_filename_prefixes():
    ent, suffix, ext = bpi._entities(
        "tpl-MNI152_space-civet_den-41k_hemi-L_regfusion.txt"
    )
    assert ent == {
        "template": "MNI152", "space": "civet",
        "density": "41k", "hemi": "L",
    }
    assert suffix == "regfusion" and ext == ".txt"


def test_entities_source_space_kept_for_annotations():
    ent, suffix, ext = bpi._entities(
        "source-abagen_desc-genepc1_space-fsaverage_den-10k_hemi-L_"
        "feature.func.gii"
    )
    assert ent["source"] == "abagen" and ent["space"] == "fsaverage"
    assert ent["density"] == "10k" and "den" not in ent
    assert suffix == "feature" and ext == ".func.gii"


def test_entities_metadata_files_have_no_entities():
    for name in ("LICENSE", "template_description.json", "annotations.json"):
        ent, suffix, ext = bpi._entities(name)
        assert ent == {} and suffix is None and ext is None


# --------------------------------------------------------------------------- #
# pure builders                                                               #
# --------------------------------------------------------------------------- #

def _rows(dataset, *relpaths):
    return [
        {"dataset": dataset, "relpath": r, "bytes": 1,
         "md5": "m" * 32, "sha256": f"{i:064d}"}
        for i, r in enumerate(relpaths)
    ]


def test_registry_is_two_column_namespaced_and_sorted():
    files = _rows("tpl-B", "LICENSE") + _rows("tpl-A", "LICENSE")
    text = bpi.build_registry(files)
    lines = text.splitlines()
    # namespaced by dataset (both ship a LICENSE — bare keys would collide)
    assert lines[0].startswith("tpl-A/LICENSE sha256:")
    assert lines[1].startswith("tpl-B/LICENSE sha256:")
    assert all(len(ln.split()) == 2 for ln in lines)  # pooch 2-column


def test_mirror_index_records_and_counts():
    files = _rows(
        "tpl-SUIT",
        "tpl-SUIT_den-32k_hemi-L_pial.surf.gii",
        "template_description.json",
    )
    idx = bpi.build_mirror_index(files)
    assert idx["datasets"]["tpl-SUIT"]["n_files"] == 2
    rec = next(f for f in idx["files"] if f["relpath"].endswith(".surf.gii"))
    assert rec["entities"] == {"template": "SUIT", "density": "32k",
                               "hemi": "L"}
    assert rec["md5"] and rec["sha256"]


def test_hosts_projects_single_and_sharded():
    dois = {
        "tpl-SUIT": {
            "zenodo_doi": "10.5281/zenodo.1",
            "zenodo_concept_doi": "10.5281/zenodo.0",
            "zenodo_deposition_id": 999,  # internal — must be dropped
        },
        "annotations": {
            "zenodo_shards": [
                {"shard": 0, "zenodo_doi": "10.5281/zenodo.3",
                 "zenodo_concept_doi": "10.5281/zenodo.2",
                 "zenodo_deposition_id": 3},
                {"shard": 1, "zenodo_doi": "10.5281/zenodo.5",
                 "zenodo_concept_doi": "10.5281/zenodo.4",
                 "zenodo_deposition_id": 5},
            ],
            "zenodo_shard_map": {"a": 0, "b": 1},
        },
    }
    hosts = bpi.build_hosts(dois, ["annotations", "tpl-SUIT"])["hosts"]
    # single: whole-deposit zenodo_doi, dataverse null, no deposition id
    assert hosts["tpl-SUIT"]["zenodo_doi"] == "10.5281/zenodo.1"
    assert hosts["tpl-SUIT"]["dataverse_doi"] is None
    assert "zenodo_deposition_id" not in hosts["tpl-SUIT"]
    # sharded: per-file map + shard DOIs, no single zenodo_doi
    ann = hosts["annotations"]
    assert "zenodo_doi" not in ann
    assert ann["zenodo_shard_map"] == {"a": 0, "b": 1}
    assert [s["zenodo_doi"] for s in ann["zenodo_shards"]] == [
        "10.5281/zenodo.3", "10.5281/zenodo.5"]
    assert all("zenodo_deposition_id" not in s for s in ann["zenodo_shards"])


# --------------------------------------------------------------------------- #
# full run against a synthetic staging tree                                   #
# --------------------------------------------------------------------------- #

def _seed(tmp_path, monkeypatch):
    """A two-dataset staging tree + ledger: one whole, one 2-shard."""
    staging = tmp_path / "staging"
    ledger = tmp_path / "dois.json"

    suit_f = "tpl-SUIT_den-32k_hemi-L_pial.surf.gii"
    ann_a = ("source-abagen_desc-genepc1_space-fsaverage_den-10k_hemi-L_"
             "feature.func.gii")
    ann_b = ("source-raichle_desc-cbf_space-fsLR_den-164k_hemi-R_"
             "feature.func.gii")

    (staging / "tpl-SUIT").mkdir(parents=True)
    (staging / "tpl-SUIT" / "mirror_index.partial.json").write_text(
        json.dumps({"dataset": "tpl-SUIT", "files": [
            {"relpath": "LICENSE", "bytes": 1, "md5": "m" * 32,
             "sha256": "a" * 64},
            {"relpath": suit_f, "bytes": 2, "md5": "n" * 32,
             "sha256": "b" * 64},
        ]}))

    (staging / "annotations").mkdir(parents=True)
    (staging / "annotations" / "annotations.json").write_text('{"x": 1}\n')
    (staging / "annotations" / "mirror_index.partial.json").write_text(
        json.dumps({"dataset": "annotations", "files": [
            {"relpath": "annotations.json", "bytes": 9, "md5": "p" * 32,
             "sha256": "c" * 64},
            {"relpath": ann_a, "bytes": 3, "md5": "q" * 32,
             "sha256": "d" * 64},
            {"relpath": ann_b, "bytes": 4, "md5": "r" * 32,
             "sha256": "e" * 64},
        ]}))

    ledger.write_text(json.dumps({"_schema": "t", "datasets": {
        "tpl-SUIT": {"zenodo_doi": "10.5281/zenodo.1",
                     "zenodo_concept_doi": "10.5281/zenodo.0"},
        "annotations": {
            "zenodo_shards": [
                {"shard": 0, "zenodo_doi": "10.5281/zenodo.3",
                 "zenodo_concept_doi": "10.5281/zenodo.2"},
                {"shard": 1, "zenodo_doi": "10.5281/zenodo.5",
                 "zenodo_concept_doi": "10.5281/zenodo.4"},
            ],
            "zenodo_shard_map": {"annotations.json": 0, ann_a: 0, ann_b: 1},
        },
    }}))
    monkeypatch.setattr(common, "DOIS_PATH", ledger)
    return staging


def test_run_emits_four_artefacts_leaving_osf_untouched(tmp_path,
                                                        monkeypatch):
    staging = _seed(tmp_path, monkeypatch)
    out = tmp_path / "data"
    out.mkdir()
    (out / "osf.json").write_text('{"legacy": true}\n')

    rc = bpi.run(_ns(staging_dir=str(staging), out_dir=str(out),
                     dry_run=False))
    assert rc == 0
    for name in ("registry.txt", "mirror_index.json", "hosts.json",
                 "annotations.json"):
        assert (out / name).is_file()
    # osf.json is left in place — the rename to osf-legacy.json lands in M5
    # (utils.py still reads osf.json at import; M4 must not break the wheel).
    assert (out / "osf.json").read_text() == '{"legacy": true}\n'
    assert not (out / "osf-legacy.json").exists()
    # annotations.json copied verbatim from staging
    assert (out / "annotations.json").read_text() == '{"x": 1}\n'


def test_run_output_loads_through_pooch_and_resolves(tmp_path, monkeypatch):
    staging = _seed(tmp_path, monkeypatch)
    out = tmp_path / "data"
    assert bpi.run(_ns(staging_dir=str(staging), out_dir=str(out),
                       dry_run=False)) == 0

    pooch = pytest.importorskip("pooch")
    loader = pooch.create(path=out, base_url="", registry=None)
    loader.load_registry(str(out / "registry.txt"))
    assert len(loader.registry) == 5  # 2 + 3 files, namespaced
    assert all(v.startswith("sha256:") for v in loader.registry.values())

    idx = json.loads((out / "mirror_index.json").read_text())
    hosts = json.loads((out / "hosts.json").read_text())["hosts"]

    # try_match-shaped offline query resolves to exactly the SUIT file
    hit = [f for f in idx["files"]
           if f["entities"].get("template") == "SUIT"
           and f["entities"].get("hemi") == "L"]
    assert len(hit) == 1
    assert hit[0]["relpath"] == "tpl-SUIT_den-32k_hemi-L_pial.surf.gii"

    # no dangling: every indexed file resolves to a DOI (per-shard for annos)
    def resolve(f):
        h = hosts[f["dataset"]]
        if "zenodo_shards" in h:
            shard = h["zenodo_shard_map"].get(f["relpath"])
            m = {s["shard"]: s["zenodo_doi"] for s in h["zenodo_shards"]}
            return m.get(shard)
        return h.get("zenodo_doi") or h.get("dataverse_doi")
    assert all(resolve(f) for f in idx["files"])
    # the shard-1 file resolves to shard 1's DOI specifically
    b = next(f for f in idx["files"]
             if f["relpath"].startswith("source-raichle"))
    assert resolve(b) == "10.5281/zenodo.5"


def test_run_is_deterministic(tmp_path, monkeypatch):
    staging = _seed(tmp_path, monkeypatch)
    out1, out2 = tmp_path / "d1", tmp_path / "d2"
    bpi.run(_ns(staging_dir=str(staging), out_dir=str(out1), dry_run=False))
    bpi.run(_ns(staging_dir=str(staging), out_dir=str(out2), dry_run=False))
    for name in ("registry.txt", "mirror_index.json", "hosts.json"):
        assert (out1 / name).read_bytes() == (out2 / name).read_bytes()


def test_run_refuses_when_ledger_empty(tmp_path, monkeypatch):
    ledger = tmp_path / "dois.json"
    ledger.write_text(json.dumps({"_schema": "t", "datasets": {}}))
    monkeypatch.setattr(common, "DOIS_PATH", ledger)
    rc = bpi.run(_ns(staging_dir=str(tmp_path / "staging"),
                     out_dir=str(tmp_path / "data"), dry_run=False))
    assert rc == 1  # nothing published yet — nothing to bake

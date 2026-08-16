# -*- coding: utf-8 -*-
"""
Offline tests for the M0 snapshot planner (no network).

Run from the repo root:  pytest tools/deposit/tests
"""

import json

from tools.deposit.snapshot_osf import (
    OSF_JSON,
    build_plan,
    _classify,
)


def _real_osf_data():
    return json.loads(OSF_JSON.read_text(encoding="utf-8"))


def test_plan_covers_every_downloadable_file():
    plan = build_plan(_real_osf_data())
    # 14 atlas archives + 124 annotations (all with list-form urls)
    assert len(plan) == 138


def test_grh4d_is_the_only_out_of_scope_item():
    plan = build_plan(_real_osf_data())
    skipped = [it for it in plan if _classify(it) is not None]
    assert len(skipped) == 1
    (only,) = skipped
    assert only["project"] == "grh4d"
    assert "D3" in _classify(only)


def test_in_scope_count_is_137():
    plan = build_plan(_real_osf_data())
    in_scope = [it for it in plan if _classify(it) is None]
    assert len(in_scope) == 137
    assert {it["project"] for it in in_scope} == {"4mw3a", "qpjx6"}


def test_atlas_relpaths_are_tar_gz_and_unique():
    plan = build_plan(_real_osf_data())
    relpaths = [f"{it['project']}/{it['relpath']}" for it in plan]
    assert len(relpaths) == len(set(relpaths))  # no collisions
    tarballs = [it for it in plan if it["relpath"].endswith(".tar.gz")]
    assert len(tarballs) == 14


def test_synthetic_flat_and_nested_shapes():
    data = {
        "flatatlas": {"url": ["4mw3a", "aaa"], "md5": "0" * 32},
        "nestedatlas": {
            "41k": {"url": ["4mw3a", "bbb"], "md5": "1" * 32},
        },
        "annotations": [
            {
                "url": ["qpjx6", "ccc"],
                "checksum": "2" * 32,
                "rel_path": "src/desc/space",
                "fname": "source-src_desc-desc_space-space_feature.func.gii",
            },
            {"url": None},  # malformed → dropped by the planner
        ],
    }
    plan = build_plan(data)
    relpaths = {it["relpath"] for it in plan}
    assert "flatatlas.tar.gz" in relpaths
    assert "tpl-nestedatlas_granularity-41k.tar.gz" in relpaths
    assert len(plan) == 3  # the None-url annotation is excluded

# -*- coding: utf-8 -*-
"""
M2 driver — stage + checksum the whole corpus, then emit corpus products.

One reproducible, idempotent run (MIGRATION_IMPLEMENTATION.md §4): rebuild
every ``<staging>/<dataset>/`` tree from the M0 snapshot + the neurocore
repos, dual-hash it, then generate the corpus-level artefacts:

    provenance/<source>.json   one stub per annotation source (unified model)
    <staging>/annotations/annotations.json  the corpus index (ships in-deposit)
    <staging>/DEDUP_REPORT.md  the kept-N / kept-R / dropped audit ledger

Pure-local; no host contact, no credentials. Auth-gated deposit (M3) is a
separate, maintainer-run step. Run from the repo root:

    .venv/bin/python -m tools.deposit.run_m2 \
        --neurocore /Users/rastko/dev/neurocore
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path
from types import SimpleNamespace

from . import checksum, common, corpus, stage

# The full M2 pass list: (dataset, pass_name, source-subpath-kind).
# ``source`` resolves against the snapshot or the neurocore repo below.
_SNAP = "snapshot"
_NC = "neurocore"

# neurocore sub-paths (relative to --neurocore).
_ENIGMA_SURF = "ENIGMA/enigmatoolbox/datasets/surfaces"
_SUITPY_SURF = "SUITPy/SUITPy/surfaces"
_HCP_DATA = "hcp-utils/hcp_utils/data"

# (dataset, pass_name, source_kind, source_subpath)
PASSES = [
    ("annotations", "neuromaps-osf", _SNAP, "4mw3a"),
    ("annotations", "hypercoil", _SNAP, "qpjx6"),
    ("tpl-civet", "neuromaps-osf", _SNAP, "4mw3a"),
    ("tpl-fsaverage", "neuromaps-osf", _SNAP, "4mw3a"),
    ("tpl-fsaverage", "enigma", _NC, _ENIGMA_SURF),
    ("tpl-fsLR", "neuromaps-osf", _SNAP, "4mw3a"),
    ("tpl-fsLR", "hcp", _NC, _HCP_DATA),
    ("tpl-fsLR", "enigma", _NC, _ENIGMA_SURF),
    ("tpl-MNI152", "neuromaps-osf", _SNAP, "4mw3a"),
    ("xfm-regfusion", "neuromaps-osf", _SNAP, "4mw3a"),
    ("tpl-SUIT", "suitpy", _NC, _SUITPY_SURF),
    ("tpl-ENIGMA", "enigma", _NC, _ENIGMA_SURF),
    ("tpl-hippunfold", "enigma", _NC, _ENIGMA_SURF),
]


def _resolve(kind: str, sub: str, snapshot: Path, neurocore: Path) -> Path:
    return (snapshot if kind == _SNAP else neurocore) / sub


def run(args: argparse.Namespace) -> int:
    snapshot = common.snapshot_dir(args.snapshot_dir)
    staging = common.staging_dir(args.staging_dir)
    neurocore = Path(args.neurocore).expanduser()

    for src in (snapshot, neurocore):
        if not src.exists():
            print(f"error: source tree not found: {src}")
            return 1

    # 0. Unified annotation-source provenance stubs (committed; never clobber).
    written, skipped = corpus.gen_annotation_provenance()
    print(
        f"provenance: {len(written)} annotation-source stub(s) written, "
        f"{len(skipped)} kept as-is"
    )

    # 1. Rebuild every dataset tree from scratch (idempotent full run).
    datasets = []
    for ds, *_ in PASSES:
        if ds not in datasets:
            datasets.append(ds)
    for ds in datasets:
        root = common.dataset_dir(ds, staging=staging)
        if root.exists():
            shutil.rmtree(root)

    # 2. Stage every pass in order (multi-pass datasets accumulate).
    rc = 0
    for ds, pass_name, kind, sub in PASSES:
        source = _resolve(kind, sub, snapshot, neurocore)
        ns = SimpleNamespace(
            dataset=ds, source_name=pass_name, source=str(source),
            staging_dir=str(staging), dry_run=False,
        )
        rc |= stage.run(ns)

    # 3. Dual-hash each dataset once, after all its passes.
    for ds in datasets:
        ns = SimpleNamespace(
            dataset=ds, staging_dir=str(staging), verbose=False,
        )
        rc |= checksum.run(ns)

    # 4. Corpus products.
    #    annotations.json is the per-source index consumers read; it ships
    #    *inside* the annotations deposit. Write it into the dataset dir (its
    #    per-file sha256 comes from the mirror index just built in step 3),
    #    then re-checksum that one dataset so annotations.json itself enters
    #    the registry like every other uploaded payload file.
    ann_dir = common.dataset_dir("annotations", staging=staging)
    ann_out = ann_dir / "annotations.json"
    n_ann = corpus.write_annotations_json(staging, ann_out)
    print(f"annotations.json: {n_ann} files -> {ann_out}")
    rc |= checksum.run(SimpleNamespace(
        dataset="annotations", staging_dir=str(staging), verbose=False,
    ))

    report_out = staging / "DEDUP_REPORT.md"
    corpus.write_dedup_report(staging, report_out)
    print(f"DEDUP_REPORT.md -> {report_out}")

    print(f"\nM2 {'OK' if rc == 0 else 'completed WITH PROBLEMS'} "
          f"(staging: {staging})")
    return rc


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="deposit.run_m2")
    p.add_argument(
        "--neurocore",
        default="/Users/rastko/dev/neurocore",
        help="path to the neurocore repos (ENIGMA / SUITPy / hcp-utils)",
    )
    p.add_argument(
        "--snapshot-dir", default=None,
        help="M0 snapshot root (default: $LYTEMAPS_SNAPSHOT_DIR)",
    )
    p.add_argument(
        "--staging-dir", default=None,
        help="staging root (default: $LYTEMAPS_STAGING_DIR)",
    )
    return p


def main(argv=None) -> int:
    return run(build_parser().parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())

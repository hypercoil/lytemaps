# -*- coding: utf-8 -*-
"""
``deposit checksum`` — dual-hash a staged dataset (D5).

Walks ``<staging>/<dataset>/`` (excluding the generated sidecars), computes
md5 **and** sha256 for every file, and writes two per-dataset artefacts that
M4 concatenates into the shipped index:

    registry.partial.txt        pooch-native `relpath sha256:<hash>`
    mirror_index.partial.json   {dataset, files:[{relpath,bytes,md5,sha256}]}

(md5 is kept in the mirror index, not the registry: pooch reads a 3rd
registry column as a per-file URL, so the registry stays two-column.)

Deterministic: identical bytes ⇒ identical output (§3.4). Pure-local; no
network, no credentials.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from . import common

# Generated files that must not checksum themselves back into the registry.
SIDECARS = {
    "registry.partial.txt",
    "mirror_index.partial.json",
    ".stagelog.json",
}


def _iter_files(root: Path):
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if path.name in SIDECARS:
            continue
        yield path


def collect_rows(dataset_root: Path) -> list[dict]:
    """Dual-hash every non-sidecar file under ``dataset_root``."""
    rows: list[dict] = []
    for path in _iter_files(dataset_root):
        nbytes, md5, sha256 = common.dual_hash(path)
        rows.append(
            {
                "relpath": str(path.relative_to(dataset_root)),
                "bytes": nbytes,
                "md5": md5,
                "sha256": sha256,
            }
        )
    return rows


def run(args: argparse.Namespace) -> int:
    root = common.dataset_dir(
        args.dataset, staging=common.staging_dir(args.staging_dir)
    )
    if not root.is_dir():
        print(f"error: staged dataset not found: {root}")
        return 1

    rows = collect_rows(root)
    if not rows:
        print(f"error: no files to checksum under {root}")
        return 1

    common.write_registry(root / "registry.partial.txt", rows)
    common.write_mirror_index(
        root / "mirror_index.partial.json", args.dataset, rows
    )
    total = sum(r["bytes"] for r in rows)
    print(
        f"checksum {args.dataset}: {len(rows)} files, {total:,} bytes "
        f"-> registry.partial.txt + mirror_index.partial.json"
    )
    if args.verbose:
        for r in rows:
            print(f"  {r['sha256']}  {r['relpath']}")
    return 0


def add_parser(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--dataset", required=True, help="dataset id, e.g. tpl-SUIT"
    )
    p.add_argument(
        "--staging-dir",
        default=None,
        help="staging root (default: $LYTEMAPS_STAGING_DIR)",
    )
    p.add_argument("-v", "--verbose", action="store_true")
    p.set_defaults(func=run)

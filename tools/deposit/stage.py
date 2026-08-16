# -*- coding: utf-8 -*-
"""
``deposit stage`` — reorganise a source into a deposit-ready ``tpl-*`` tree.

Copies source meshes/volumes into ``<staging>/<dataset>/``, renames them to
canonical BIDS entities (the D4 labelling — ``space-{SUIT,SPM,FSL,MNISymC}``,
``desc-MSMAll``, ``desc-enigma``, ``tpl-hippunfold``, ``tpl-ENIGMA``), drops
duplicate formats (§6.4 — one GIfTI per mesh), and writes
``template_description.json`` + ``LICENSE`` from the per-source provenance
template.

Scaffold status (M1): the surrounding machinery — provenance merge,
descriptor emission + schema validation, the ``entities.normalise``
self-check, and ``LICENSE`` emission — is complete and testable now. The
per-dataset copy/rename transform is a registered stub (``_STAGERS``); M2
fills one in per dataset in §4.1 and this file grows with them.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Callable

from lytemaps.entities import normalise  # the shipped parser (§3.4)

from . import common

# Filename-prefix → canonical-entity aliases the shipped ``normalise`` does
# not carry (it maps *query* keys; these are *filename* prefixes). Kept
# minimal and explicit so the self-check still defers vocabulary authority
# to the shipped parser.
FILENAME_ALIASES = {"tpl": "template"}

# Best-effort dataset → provenance-source default; override with
# ``--source-name``. Datasets that draw on more than one lineage
# (e.g. tpl-fsLR = hcp MSMAll deltas + neuromaps-osf redundancy) stage in
# more than one pass, one ``--source-name`` each.
DATASET_SOURCE = {
    "tpl-civet": "civet",
    "tpl-SUIT": "suitpy",
    "tpl-ENIGMA": "enigma",
    "tpl-hippunfold": "hcp",
    "tpl-fsLR": "hcp",
    "xfm-regfusion": "regfusion",
    "annotations": "neuromaps-osf",
}


# --------------------------------------------------------------------------- #
# Filename self-check (defers vocabulary to the shipped parser)               #
# --------------------------------------------------------------------------- #

def parse_bids_filename(name: str) -> dict:
    """Split a BIDS-style filename into an ``entity -> value`` mapping.

    ``source-x_desc-y_space-z_den-41k_hemi-L_pial.surf.gii`` becomes
    ``{'source':'x', 'desc':'y', 'space':'z', 'den':'41k',
    'hemi':'L', 'suffix':'pial', 'extension':'.surf.gii'}``.
    """
    stem = name
    ext = ""
    while "." in stem:
        stem, dot_ext = stem.rsplit(".", 1)
        ext = f".{dot_ext}{ext}"
    parts = stem.split("_")
    out: dict[str, str] = {}
    for part in parts[:-1]:
        if "-" not in part:
            raise ValueError(f"non-entity segment {part!r} in {name!r}")
        key, value = part.split("-", 1)
        out[key] = value
    out["suffix"] = parts[-1]
    if ext:
        out["extension"] = ext
    return out


def self_check_filename(name: str) -> None:
    """Assert every entity in ``name`` resolves through ``normalise``.

    Raises ``ValueError`` (from the shipped parser) on any unknown entity —
    this is the §3.4 acceptance gate that staged filenames are canonical.
    """
    entities = parse_bids_filename(name)
    query = {
        FILENAME_ALIASES.get(k, k): v
        for k, v in entities.items()
        if k not in ("suffix", "extension")
    }
    normalise(query, context="surface")  # raises on unknown entity


# --------------------------------------------------------------------------- #
# Descriptor emission (extended templateflow schema, §3.5)                    #
# --------------------------------------------------------------------------- #

def build_descriptor(provenance: dict, dataset: str, files: list[str]) -> dict:
    """Merge a provenance template with per-file entity data.

    Fixed fields come from ``provenance/<source>.json``; the ``den`` and
    ``space`` sub-objects summarise which densities and spaces are covered.
    New-vs-templateflow keys are always present (null where inapplicable) so
    the shipped reader can assume them.
    """
    dens: set[str] = set()
    spaces: set[str] = set()
    for name in files:
        ent = parse_bids_filename(name)
        if "den" in ent:
            dens.add(ent["den"])
        if "space" in ent:
            spaces.add(ent["space"])
    descriptor = {key: provenance.get(key) for key in common.PROVENANCE_KEYS}
    descriptor["Identifier"] = dataset
    descriptor["Name"] = provenance.get("Name", dataset)
    descriptor["den"] = {d: {} for d in sorted(dens)}
    descriptor["space"] = {s: {} for s in sorted(spaces)}
    return descriptor


def emit_descriptor(
    dataset_root: Path, provenance: dict, dataset: str, files: list[str]
) -> list[str]:
    """Write ``template_description.json`` + ``LICENSE``; return problems."""
    descriptor = build_descriptor(provenance, dataset, files)
    problems = common.validate_descriptor(descriptor)
    (dataset_root / "template_description.json").write_text(
        json.dumps(descriptor, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    license_text = provenance.get("_LicenseText")
    if license_text:
        (dataset_root / "LICENSE").write_text(
            license_text, encoding="utf-8"
        )
    return problems


# --------------------------------------------------------------------------- #
# Per-dataset stagers (the copy/rename transform — filled in M2)              #
# --------------------------------------------------------------------------- #

# dataset -> callable(source: Path, dataset_root: Path) -> list[str]
# Each returns the list of staged relpaths it produced. Registered stubs
# keep the CLI honest: a dataset with no stager fails loudly rather than
# silently emitting an empty tree.
_STAGERS: dict[str, Callable[[Path, Path], list[str]]] = {}


def _run_stager(dataset: str, source: Path, dataset_root: Path) -> list[str]:
    stager = _STAGERS.get(dataset)
    if stager is None:
        raise NotImplementedError(
            f"no stager registered for {dataset!r} yet — the per-dataset "
            f"copy/rename transform (D4 labelling, §6.4 format drop) lands "
            f"in M2 (MIGRATION_IMPLEMENTATION.md §4). The descriptor, "
            f"checksum, and verify machinery around it is ready."
        )
    return stager(source, dataset_root)


# --------------------------------------------------------------------------- #
# Driver                                                                      #
# --------------------------------------------------------------------------- #

def run(args: argparse.Namespace) -> int:
    source = Path(args.source).expanduser()
    if not args.dry_run and not source.exists():
        print(f"error: source not found: {source}")
        return 1

    source_name = args.source_name or DATASET_SOURCE.get(args.dataset)
    if source_name is None:
        print(
            f"error: no provenance source known for {args.dataset!r}; "
            f"pass --source-name"
        )
        return 1
    try:
        provenance = common.load_provenance(source_name)
    except FileNotFoundError as exc:
        print(f"error: {exc}")
        return 1

    dataset_root = common.dataset_dir(
        args.dataset, staging=common.staging_dir(args.staging_dir)
    )

    if args.dry_run:
        print(
            f"stage (dry-run) {args.dataset} <- {source} "
            f"[provenance: {source_name}]"
        )
        print(f"  would write tree under {dataset_root}")
        return 0

    dataset_root.mkdir(parents=True, exist_ok=True)
    try:
        staged = _run_stager(args.dataset, source, dataset_root)
    except NotImplementedError as exc:
        print(f"error: {exc}")
        return 2

    problems: list[str] = []
    for relpath in staged:
        try:
            self_check_filename(Path(relpath).name)
        except ValueError as exc:
            problems.append(f"filename self-check: {relpath}: {exc}")

    problems += emit_descriptor(dataset_root, provenance, args.dataset, staged)

    if problems:
        print(f"stage {args.dataset}: {len(problems)} problem(s):")
        for p in problems:
            print(f"  - {p}")
        return 1

    print(f"stage {args.dataset}: {len(staged)} files -> {dataset_root}")
    return 0


def add_parser(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--source",
        required=True,
        help="source repo or the M0 snapshot dir",
    )
    p.add_argument(
        "--dataset", required=True, help="dataset id, e.g. tpl-SUIT"
    )
    p.add_argument(
        "--source-name",
        default=None,
        help="provenance template name (default: inferred from --dataset)",
    )
    p.add_argument(
        "--staging-dir",
        default=None,
        help="staging root (default: $LYTEMAPS_STAGING_DIR)",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="print the plan; write nothing",
    )
    p.set_defaults(func=run)

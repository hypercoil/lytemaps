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
from typing import Optional

from lytemaps.entities import normalise  # the shipped parser (§3.4)

from . import common, stagers

# Filename-prefix → canonical-entity aliases the shipped ``normalise`` does
# not carry (it maps *query* keys; these are *filename* prefixes). Kept
# minimal and explicit so the self-check still defers vocabulary authority
# to the shipped parser.
FILENAME_ALIASES = {"tpl": "template"}

# Files under a dataset root that are build products, not staged payload —
# excluded from the descriptor's den/space summary and from self-check.
# (``annotations.json`` is the generated corpus index: it is *uploaded* with
# the annotations deposit — the push/mirror modules key off their own,
# narrower non-payload sets — but it is neither a BIDS-named source file the
# self-check should parse nor a mesh the den/space summary should count, so it
# lives here for the stage-side and corpus-scan passes.)
_NON_PAYLOAD = {
    "template_description.json",
    "LICENSE",
    "annotations.json",
    "registry.partial.txt",
    "mirror_index.partial.json",
    ".stagelog.json",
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

def build_descriptor(
    provenance: dict,
    dataset: str,
    files: list[str],
    *,
    requires_acceptance: Optional[bool] = None,
    data_use_terms: Optional[str] = None,
) -> dict:
    """Merge a provenance template with per-file entity data.

    Fixed fields come from ``provenance/<source>.json``; the ``den`` and
    ``space`` sub-objects summarise which densities and spaces are covered.
    New-vs-templateflow keys are always present (null where inapplicable) so
    the shipped reader can assume them. ``requires_acceptance`` (when given)
    overrides the provenance value — the acceptance gate is a *dataset*
    property (§4.2): a deposit is gated iff it carries any HCP-lineage bytes,
    which the dataset spec knows and a single source template may not.
    ``data_use_terms`` likewise overrides ``DataUseTerms`` — a gated deposit
    whose own provenance is permissive (e.g. tpl-fsLR sourced from
    neuromaps-osf but bundling HCP MSMAll bytes) inherits the terms from its
    acceptance-source template.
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
    if requires_acceptance is not None:
        descriptor["RequiresAcceptance"] = requires_acceptance
    if data_use_terms is not None:
        descriptor["DataUseTerms"] = data_use_terms
    descriptor["Identifier"] = dataset
    descriptor["Name"] = provenance.get("Name", dataset)
    descriptor["den"] = {d: {} for d in sorted(dens)}
    descriptor["space"] = {s: {} for s in sorted(spaces)}
    return descriptor


def emit_descriptor(
    dataset_root: Path,
    provenance: dict,
    dataset: str,
    files: list[str],
    *,
    requires_acceptance: Optional[bool] = None,
    data_use_terms: Optional[str] = None,
) -> list[str]:
    """Write ``template_description.json`` + ``LICENSE``; return problems."""
    descriptor = build_descriptor(
        provenance, dataset, files,
        requires_acceptance=requires_acceptance,
        data_use_terms=data_use_terms,
    )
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
# Stage-log sidecar (fuel for DEDUP_REPORT.md)                                #
# --------------------------------------------------------------------------- #

STAGELOG = ".stagelog.json"


def _append_stagelog(
    dataset_root: Path, dataset: str, pass_name: str, result
) -> None:
    """Merge one pass's staged/dropped decisions into ``.stagelog.json``.

    Re-running a pass replaces that pass's entries (idempotent), so the
    aggregated report never double-counts across re-runs.
    """
    path = dataset_root / STAGELOG
    doc = {"dataset": dataset, "passes": {}}
    if path.is_file():
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc.setdefault("passes", {})
    doc["passes"][pass_name] = {
        "staged": [
            {"relpath": s.relpath, "source": s.source, "class": s.cls,
             "note": s.note}
            for s in result.staged
        ],
        "dropped": [
            {"source": d.source, "reason": d.reason} for d in result.dropped
        ],
    }
    path.write_text(
        json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def _payload_files(dataset_root: Path) -> list[str]:
    """Staged payload basenames (excludes build products)."""
    return sorted(
        f.name
        for f in dataset_root.rglob("*")
        if f.is_file() and f.name not in _NON_PAYLOAD
    )


# --------------------------------------------------------------------------- #
# Driver                                                                      #
# --------------------------------------------------------------------------- #

def run(args: argparse.Namespace) -> int:
    spec = stagers.DATASETS.get(args.dataset)
    if spec is None:
        print(
            f"error: unknown dataset {args.dataset!r}; known: "
            f"{sorted(stagers.DATASETS)}"
        )
        return 1

    pass_name = args.source_name or spec.default_pass
    stager = stagers.get_stager(args.dataset, pass_name)
    if stager is None:
        known = sorted(p for (d, p) in stagers.STAGERS if d == args.dataset)
        print(
            f"error: no stager for ({args.dataset!r}, {pass_name!r}); "
            f"passes for this dataset: {known}"
        )
        return 1

    source = Path(args.source).expanduser()
    if not args.dry_run and not source.exists():
        print(f"error: source not found: {source}")
        return 1

    try:
        provenance = common.load_provenance(spec.provenance)
    except FileNotFoundError as exc:
        print(f"error: {exc}")
        return 1

    dataset_root = common.dataset_dir(
        args.dataset, staging=common.staging_dir(args.staging_dir)
    )

    if args.dry_run:
        print(
            f"stage (dry-run) {args.dataset} <- {source} "
            f"[pass: {pass_name}, provenance: {spec.provenance}]"
        )
        print(f"  would write tree under {dataset_root}")
        return 0

    dataset_root.mkdir(parents=True, exist_ok=True)
    result = stager(source, dataset_root)
    _append_stagelog(dataset_root, args.dataset, pass_name, result)

    problems: list[str] = []
    for staged in result.staged:
        try:
            self_check_filename(Path(staged.relpath).name)
        except ValueError as exc:
            problems.append(
                f"filename self-check: {staged.relpath}: {exc}"
            )

    # A gated deposit whose own provenance is permissive inherits the
    # acceptance terms from its acceptance-source template (tpl-fsLR bundles
    # HCP MSMAll bytes but is described by neuromaps-osf → pull the HCP terms).
    data_use_terms = None
    if (
        spec.requires_acceptance
        and spec.acceptance_provenance
        and not provenance.get("DataUseTerms")
    ):
        acc = common.load_provenance(spec.acceptance_provenance)
        data_use_terms = acc.get("DataUseTerms")

    # Every deposit — templates, transforms, and the annotation corpus —
    # carries a dataset-level template_description.json so the auth-gated
    # push/mirror path (which keys off that file) can upload it. For the
    # annotation corpus the descriptor is the *umbrella* (neuromaps-osf
    # provenance: CC-BY-NC-SA-4.0); per-source attribution and licensing
    # travel in annotations.json, which ships alongside inside the deposit.
    problems += emit_descriptor(
        dataset_root, provenance, args.dataset,
        _payload_files(dataset_root),
        requires_acceptance=spec.requires_acceptance,
        data_use_terms=data_use_terms,
    )

    n_new = sum(1 for s in result.staged if s.cls == "N")
    n_red = len(result.staged) - n_new
    print(
        f"stage {args.dataset} [{pass_name}]: +{len(result.staged)} files "
        f"(N={n_new} R={n_red}), {len(result.dropped)} dropped "
        f"-> {dataset_root}"
    )
    if problems:
        print(f"  {len(problems)} descriptor/self-check problem(s):")
        for p in problems:
            print(f"  - {p}")
        return 1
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
        dest="source_name",
        help="staging pass name (default: the dataset's single-pass "
             "lineage); e.g. hcp / enigma / neuromaps-osf for tpl-fsLR",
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

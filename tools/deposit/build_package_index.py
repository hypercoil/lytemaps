# -*- coding: utf-8 -*-
"""
``deposit build-index`` — M4: bake the shipped in-package index (§6).

Turns the deposited layout + the DOI ledger into the four committed
artefacts the shipped package consumes, under
``src/lytemaps/datasets/data/``:

    registry.txt        pooch-native ``<dataset>/<relpath> sha256:<hash>``
    mirror_index.json   offline entity->path index (mirror.try_match)
    hosts.json          dataset -> {dataverse_doi, zenodo resolution}
    annotations.json    the finalised corpus provenance index (copied)

Retiring the legacy ``osf.json`` -> ``osf-legacy.json`` (§6.1) is *not*
done here: ``datasets/utils.py`` still reads ``osf.json`` at import, so
the rename would break ``import lytemaps``. That mechanical move lands in
M5, atomically with the ``utils.py`` rewrite that stops reading it —
keeping the M0–M4 "zero shipping-code impact" invariant intact.

Everything is **generated, never hand-edited** — a re-deposit re-emits
byte-identical files (sorted, deterministic), so CI can assert
"index matches a fresh regeneration". Inputs are the per-dataset
``mirror_index.partial.json`` M2 wrote into each staging tree plus
``dois.json``; no host contact, no credentials. A dataset is baked iff
it is *published* (carries a DOI in the ledger); until Dataverse is
back the Zenodo DOIs stand alone (``dataverse_doi: null``).
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from typing import Optional

from lytemaps.entities import ALIASES, CANONICAL_ENTITIES

from . import common

# Shipped data dir (committed): destination of the four artefacts.
DATA_DIR = common.REPO_ROOT / "src" / "lytemaps" / "datasets" / "data"

# Filename-prefix -> canonical entity the query-key ``ALIASES`` miss
# (``tpl-`` is a filename prefix, not a query alias). Combined with
# ``ALIASES`` (den->density, res->resolution, from/to->*_template) this
# maps every staged filename onto the canonical vocabulary.
_ENTITY_ALIASES = {"tpl": "template", **ALIASES}

# Deposit metadata files that ship inside every dataset but carry no BIDS
# entities — they answer no entity query, so they are indexed with an empty
# entity dict rather than run through the (BIDS-only) filename parser.
_METADATA_FILES = frozenset(
    {"LICENSE", "template_description.json", "annotations.json"}
)


# --------------------------------------------------------------------------- #
# Entity extraction                                                           #
# --------------------------------------------------------------------------- #

def _entities(relpath: str) -> tuple[dict, Optional[str], Optional[str]]:
    """Parse ``relpath``'s basename into ``(entities, suffix, extension)``.

    Entity keys are canonicalised (``tpl->template``, ``den->density``, …)
    and validated against :data:`CANONICAL_ENTITIES`. Metadata files with
    no BIDS entities (``LICENSE``, ``annotations.json``) yield an empty
    entity dict — they ship in the deposit but answer no entity query.
    """
    from .stage import parse_bids_filename

    if Path(relpath).name in _METADATA_FILES:
        return {}, None, None

    parsed = parse_bids_filename(Path(relpath).name)
    suffix = parsed.pop("suffix", None)
    extension = parsed.pop("extension", None)
    entities: dict[str, str] = {}
    for key, value in parsed.items():
        canon = _ENTITY_ALIASES.get(key, key)
        if canon not in CANONICAL_ENTITIES:
            raise ValueError(
                f"{relpath}: entity {key!r} -> {canon!r} is not canonical"
            )
        entities[canon] = value
    return entities, suffix, extension


# --------------------------------------------------------------------------- #
# Inputs                                                                      #
# --------------------------------------------------------------------------- #

def _load_partial(dataset: str, staging: Path) -> list[dict]:
    """Load a dataset's ``mirror_index.partial.json`` file rows."""
    path = common.dataset_dir(dataset, staging=staging) / (
        "mirror_index.partial.json"
    )
    if not path.is_file():
        raise FileNotFoundError(
            f"{dataset}: no mirror_index.partial.json at {path}; run "
            f"`deposit checksum` (or run_m2) first"
        )
    return json.loads(path.read_text(encoding="utf-8"))["files"]


def _published(dois: dict) -> list[str]:
    """Ledger datasets that carry a resolvable DOI (Dataverse or Zenodo)."""
    out = []
    for ds, entry in dois.items():
        if (
            entry.get("dataverse_doi")
            or entry.get("zenodo_doi")
            or entry.get("zenodo_shards")
        ):
            out.append(ds)
    return sorted(out)


# --------------------------------------------------------------------------- #
# Artefact builders                                                           #
# --------------------------------------------------------------------------- #

def build_registry(files: list[dict]) -> str:
    """pooch-native two-column registry, keyed ``<dataset>/<relpath>``.

    Namespaced by dataset because per-dataset relpaths collide across
    deposits (every dataset ships a ``LICENSE`` / ``template_description``).
    sha256 only — pooch reads a 3rd column as a per-file URL; the legacy
    md5 (D5 cache continuity) rides in ``mirror_index.json`` alongside.
    """
    lines = sorted(
        f"{f['dataset']}/{f['relpath']} sha256:{f['sha256']}" for f in files
    )
    return "\n".join(lines) + "\n"


def build_mirror_index(files: list[dict]) -> dict:
    """The offline entity->path index ``mirror.try_match`` consults."""
    records = []
    counts: dict[str, int] = {}
    for f in sorted(files, key=lambda r: (r["dataset"], r["relpath"])):
        entities, suffix, extension = _entities(f["relpath"])
        records.append(
            {
                "dataset": f["dataset"],
                "relpath": f["relpath"],
                "entities": entities,
                "suffix": suffix,
                "extension": extension,
                "bytes": f["bytes"],
                "md5": f["md5"],
                "sha256": f["sha256"],
            }
        )
        counts[f["dataset"]] = counts.get(f["dataset"], 0) + 1
    return {
        "_schema": (
            "files:[{dataset, relpath, entities:{canonical->value}, "
            "suffix, extension, bytes, md5, sha256}]; try_match filters by "
            "canonical entities, resolves the DOI via hosts.json[dataset]"
        ),
        "datasets": {ds: {"n_files": n} for ds, n in sorted(counts.items())},
        "files": records,
    }


def build_hosts(dois: dict, datasets: list[str]) -> dict:
    """``dataset -> {dataverse_doi, zenodo resolution}`` for the mirror.

    Public identifiers only (deposition ids — internal upload state — are
    dropped). A >100-file deposit resolves per file via ``zenodo_shards`` +
    ``zenodo_shard_map``; every other deposit resolves whole under one
    ``zenodo_doi``. ``dataverse_doi`` is ``null`` until Harvard is back.
    """
    hosts = {}
    for ds in datasets:
        entry = dois[ds]
        host: dict = {"dataverse_doi": entry.get("dataverse_doi")}
        if entry.get("zenodo_shards"):
            host["zenodo_shards"] = [
                {
                    "shard": s["shard"],
                    "zenodo_doi": s.get("zenodo_doi"),
                    "zenodo_concept_doi": s.get("zenodo_concept_doi"),
                }
                for s in sorted(
                    entry["zenodo_shards"], key=lambda s: s["shard"]
                )
            ]
            host["zenodo_shard_map"] = entry.get("zenodo_shard_map", {})
        else:
            host["zenodo_doi"] = entry.get("zenodo_doi")
            host["zenodo_concept_doi"] = entry.get("zenodo_concept_doi")
        hosts[ds] = host
    return {
        "_schema": (
            "hosts: dataset -> {dataverse_doi, zenodo_doi, "
            "zenodo_concept_doi}; sharded deposits carry zenodo_shards[] + "
            "zenodo_shard_map{relpath->shard} instead of a single zenodo_doi"
        ),
        "hosts": hosts,
    }


# --------------------------------------------------------------------------- #
# Driver                                                                      #
# --------------------------------------------------------------------------- #

def _write_json(path: Path, doc: dict) -> None:
    path.write_text(
        json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def run(args: argparse.Namespace) -> int:
    staging = common.staging_dir(args.staging_dir)
    data_dir = Path(args.out_dir) if args.out_dir else DATA_DIR
    dois = common.load_dois()

    datasets = _published(dois)
    if not datasets:
        print("error: no published datasets in dois.json — deposit (M3) first")
        return 1

    # Gather every published dataset's files, tagged with its dataset id.
    files: list[dict] = []
    try:
        for ds in datasets:
            for row in _load_partial(ds, staging):
                files.append({"dataset": ds, **row})
    except FileNotFoundError as exc:
        print(f"error: {exc}")
        return 1

    try:
        mirror_index = build_mirror_index(files)
    except ValueError as exc:
        print(f"error: {exc}")
        return 1
    registry = build_registry(files)
    hosts = build_hosts(dois, datasets)
    ann_src = common.dataset_dir("annotations", staging=staging) / (
        "annotations.json"
    )

    if args.dry_run:
        print(f"build-index (dry-run): {len(datasets)} dataset(s), "
              f"{len(files)} files -> {data_dir}")
        for ds in datasets:
            n = mirror_index["datasets"][ds]["n_files"]
            print(f"  {ds}: {n} files")
        print("  would write registry.txt, mirror_index.json, hosts.json, "
              "annotations.json")
        return 0

    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "registry.txt").write_text(registry, encoding="utf-8")
    _write_json(data_dir / "mirror_index.json", mirror_index)
    _write_json(data_dir / "hosts.json", hosts)
    if not ann_src.is_file():
        print(f"error: annotations index not staged at {ann_src}")
        return 1
    shutil.copyfile(ann_src, data_dir / "annotations.json")

    print(
        f"build-index: {len(datasets)} datasets, {len(files)} files -> "
        f"{data_dir}"
    )
    print("  registry.txt, mirror_index.json, hosts.json, annotations.json")
    gated = [d for d in datasets if not hosts["hosts"][d]["dataverse_doi"]]
    if gated:
        print(f"  note: dataverse_doi still null for {len(gated)} dataset(s) "
              f"(Zenodo-only until Harvard API restored)")
    return 0


def add_parser(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--staging-dir",
        default=None,
        help="staging root (default: $LYTEMAPS_STAGING_DIR)",
    )
    p.add_argument(
        "--out-dir",
        default=None,
        help="destination data dir (default: src/lytemaps/datasets/data)",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="print the plan; write nothing",
    )
    p.set_defaults(func=run)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="deposit.build_package_index")
    add_parser(parser)
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())

# -*- coding: utf-8 -*-
"""
Shared helpers for the M1+ deposit pipeline (dev-only, not in the wheel).

Everything the ``stage`` / ``checksum`` / ``push-dataverse`` /
``mirror-zenodo`` / ``verify`` subcommands have in common lives here:
path resolution, the dual-hash (md5 + sha256, D5), the descriptor schema
and its validator, provenance-template loading, and the DOI ledger.

Nothing here contacts a host or reads a credential — the network modules
own that. This module is import-safe and fully offline-testable.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Iterable, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPOSIT_DIR = Path(__file__).resolve().parent
PROVENANCE_DIR = DEPOSIT_DIR / "provenance"
DOIS_PATH = DEPOSIT_DIR / "dois.json"

# Snapshot (M0 output) and staging (M2 output) both live outside the repo.
DEFAULT_SNAPSHOT_DIR = Path("~/.cache/lytemaps-migration/snapshot")
DEFAULT_STAGING_DIR = Path("~/.cache/lytemaps-migration/staging")

CHUNK = 1 << 16  # 64 KiB


# --------------------------------------------------------------------------- #
# Paths                                                                       #
# --------------------------------------------------------------------------- #

def snapshot_dir(arg: Optional[str] = None) -> Path:
    raw = (
        arg
        or os.environ.get("LYTEMAPS_SNAPSHOT_DIR")
        or str(DEFAULT_SNAPSHOT_DIR)
    )
    return Path(raw).expanduser()


def staging_dir(arg: Optional[str] = None) -> Path:
    raw = (
        arg
        or os.environ.get("LYTEMAPS_STAGING_DIR")
        or str(DEFAULT_STAGING_DIR)
    )
    return Path(raw).expanduser()


def dataset_dir(dataset: str, *, staging: Optional[Path] = None) -> Path:
    """Per-dataset staging tree, e.g. ``<staging>/tpl-SUIT``."""
    return (staging or staging_dir()) / dataset


# --------------------------------------------------------------------------- #
# Hashing (D5 dual-hash: md5 for legacy cache continuity, sha256 forward)     #
# --------------------------------------------------------------------------- #

def dual_hash(path: Path) -> tuple[int, str, str]:
    """Return ``(nbytes, md5_hex, sha256_hex)`` for a file."""
    md5, sha256, nbytes = hashlib.md5(), hashlib.sha256(), 0
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK), b""):
            md5.update(chunk)
            sha256.update(chunk)
            nbytes += len(chunk)
    return nbytes, md5.hexdigest(), sha256.hexdigest()


# --------------------------------------------------------------------------- #
# Provenance templates                                                        #
# --------------------------------------------------------------------------- #

# Fixed keys every provenance/<source>.json carries. New-vs-templateflow
# keys (LicenseFile, SourceRepository, SourceCommit, DataUseTerms,
# RequiresAcceptance) are always present — null where inapplicable — so the
# shipped descriptor reader can assume them (§3.5).
PROVENANCE_KEYS = (
    "Authors",
    "License",
    "LicenseFile",
    "ReferencesAndLinks",
    "SourceRepository",
    "SourceCommit",
    "RequiresAcceptance",
    "DataUseTerms",
)


def load_provenance(source: str) -> dict:
    """Load ``provenance/<source>.json``."""
    path = PROVENANCE_DIR / f"{source}.json"
    if not path.is_file():
        raise FileNotFoundError(
            f"no provenance template for source {source!r} at {path}"
        )
    return json.loads(path.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# Descriptor schema (extended templateflow template_description.json)         #
# --------------------------------------------------------------------------- #

# Must be non-empty in every published descriptor (§3.4 acceptance).
DESCRIPTOR_REQUIRED = (
    "Authors",
    "License",
    "LicenseFile",
    "SourceRepository",
    "SourceCommit",
)


def validate_descriptor(descriptor: dict) -> list[str]:
    """Return a list of schema problems (empty ⇒ valid).

    Enforces §3.4: required fields present + non-empty, and HCP-lineage
    descriptors (``RequiresAcceptance: true``) additionally carry a
    non-empty ``DataUseTerms``. A template that is still a stub fails here
    — that is the intended gate before M3.
    """
    problems: list[str] = []
    for key in DESCRIPTOR_REQUIRED:
        if key not in descriptor:
            problems.append(f"missing required key {key!r}")
        elif not descriptor[key]:
            problems.append(f"empty required key {key!r}")
    if descriptor.get("RequiresAcceptance") and not descriptor.get(
        "DataUseTerms"
    ):
        problems.append(
            "RequiresAcceptance is true but DataUseTerms is empty"
        )
    return problems


# --------------------------------------------------------------------------- #
# DOI ledger (committed; DOIs are public identifiers, not secrets — §3.3)     #
# --------------------------------------------------------------------------- #

def load_dois() -> dict:
    """Return the ``dataset -> {…doi…}`` mapping from ``dois.json``."""
    if not DOIS_PATH.is_file():
        return {}
    doc = json.loads(DOIS_PATH.read_text(encoding="utf-8"))
    return doc.get("datasets", {})


def record_doi(dataset: str, **fields: object) -> None:
    """Merge ``fields`` into the ledger entry for ``dataset`` and save.

    Called by ``push-dataverse`` / ``mirror-zenodo`` with e.g.
    ``dataverse_doi=…`` or ``zenodo_doi=…`` / ``zenodo_concept_doi=…`` /
    ``published_utc=…``. Idempotent: re-recording overwrites those keys.
    """
    doc = {"_schema": _DOIS_SCHEMA, "datasets": {}}
    if DOIS_PATH.is_file():
        doc = json.loads(DOIS_PATH.read_text(encoding="utf-8"))
        doc.setdefault("datasets", {})
    entry = doc["datasets"].setdefault(dataset, {})
    entry.update(fields)
    doc["_schema"] = _DOIS_SCHEMA
    tmp = DOIS_PATH.with_name(DOIS_PATH.name + ".tmp")
    tmp.write_text(
        json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    tmp.replace(DOIS_PATH)


_DOIS_SCHEMA = (
    "dataset -> {dataverse_doi, zenodo_doi, zenodo_concept_doi, "
    "published_utc}; a >100-file deposit mirrors to Zenodo as shards: "
    "{zenodo_shards:[{shard, zenodo_doi, zenodo_concept_doi, "
    "zenodo_deposition_id}], zenodo_shard_map:{relpath->shard}} (Dataverse "
    "stays whole under one dataverse_doi)"
)


# --------------------------------------------------------------------------- #
# Registry / mirror-index emission (M1 checksum output; consumed by M4)       #
# --------------------------------------------------------------------------- #

def write_registry(path: Path, rows: Iterable[dict]) -> None:
    """Write a pooch-native ``relpath sha256:<hash>`` registry.

    Strictly two columns so it round-trips through ``pooch.load_registry``
    (which reads a 3rd whitespace column as a per-file *URL*, not a second
    hash — §3.4). sha256 is the forward primary; the legacy md5 (D5) rides
    in ``mirror_index.partial.json`` alongside, and M4 folds both into the
    shipped index. Deterministic (sorted) ⇒ identical bytes give an
    identical file.
    """
    lines = sorted(f"{r['relpath']} sha256:{r['sha256']}" for r in rows)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_mirror_index(path: Path, dataset: str, rows: Iterable[dict]) -> None:
    """Write the per-dataset ``mirror_index.partial.json``."""
    files = [
        {
            "relpath": r["relpath"],
            "bytes": r["bytes"],
            "md5": r["md5"],
            "sha256": r["sha256"],
        }
        for r in sorted(rows, key=lambda r: r["relpath"])
    ]
    doc = {"dataset": dataset, "files": files}
    path.write_text(
        json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

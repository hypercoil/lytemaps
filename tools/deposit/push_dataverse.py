# -*- coding: utf-8 -*-
"""
``deposit push-dataverse`` — deposit a staged dataset to Harvard Dataverse.

Native REST (D1): create/find the dataset under a parent dataverse, add every
staged file, attach dataset-level metadata from the descriptor, publish, and
capture the **DOI** into ``dois.json`` (§3.3). Idempotent — re-running against
an already-published dataset updates in place (a new version) rather than
duplicating (§3.4).

Auth-gated. Reads ``DATAVERSE_TOKEN`` / ``DATAVERSE_SERVER`` /
``DATAVERSE_PARENT`` from the environment; never runs a mutating call without
a token. ``--dry-run`` prints the exact REST calls and mutates nothing — the
real upload is the maintainer's to run (M3).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Optional

from . import common

DEFAULT_SERVER = "https://dataverse.harvard.edu"

# M4 build inputs, not dataset payload — never uploaded to a host.
_NON_PAYLOAD = {
    "registry.partial.txt",
    "mirror_index.partial.json",
    ".stagelog.json",
}


def _is_payload(path: Path) -> bool:
    return path.is_file() and path.name not in _NON_PAYLOAD


def _credentials() -> tuple[Optional[str], str, Optional[str]]:
    token = os.environ.get("DATAVERSE_TOKEN")
    server = os.environ.get("DATAVERSE_SERVER", DEFAULT_SERVER).rstrip("/")
    parent = os.environ.get("DATAVERSE_PARENT")
    return token, server, parent


def _planned_calls(
    server: str, parent: Optional[str], dataset_root: Path, existing: dict
) -> list[str]:
    """Human-readable list of the REST calls a real run would issue."""
    files = [p for p in sorted(dataset_root.rglob("*")) if _is_payload(p)]
    calls: list[str] = []
    if existing.get("dataverse_doi"):
        doi = existing["dataverse_doi"]
        calls.append(
            f"GET  {server}/api/datasets/:persistentId"
            f"?persistentId={doi}"
        )
        calls.append(
            f"POST {server}/api/datasets/:persistentId/versions/:draft "
            f"(update metadata for {doi})"
        )
    else:
        calls.append(
            f"POST {server}/api/dataverses/{parent}/datasets "
            f"(create from template_description.json)"
        )
    for f in files:
        rel = f.relative_to(dataset_root)
        calls.append(
            f"POST {server}/api/datasets/<id>/add  (file: {rel})"
        )
    calls.append(
        f"POST {server}/api/datasets/<id>/actions/:publish?type=major"
    )
    return calls


def run(args: argparse.Namespace) -> int:
    token, server, parent = _credentials()
    dataset_root = common.dataset_dir(
        args.dataset, staging=common.staging_dir(args.staging_dir)
    )
    descriptor_path = dataset_root / "template_description.json"
    if not descriptor_path.is_file():
        print(
            f"error: {args.dataset} is not staged "
            f"(no template_description.json under {dataset_root}); "
            f"run `deposit stage` + `deposit checksum` first"
        )
        return 1

    existing = common.load_dois().get(args.dataset, {})
    calls = _planned_calls(server, parent, dataset_root, existing)

    print(f"push-dataverse {args.dataset} -> {server}")
    if existing.get("dataverse_doi"):
        print(f"  (idempotent update of existing {existing['dataverse_doi']})")
    for c in calls:
        print(f"  {c}")

    if args.dry_run:
        print("  [dry-run] no host mutated")
        return 0

    if not token:
        print(
            "  error: DATAVERSE_TOKEN is unset — refusing to mutate a host "
            "without a credential. Set the token (M3) or use --dry-run."
        )
        return 2
    if not existing.get("dataverse_doi") and not parent:
        print("  error: DATAVERSE_PARENT is unset (needed to create).")
        return 2

    # Live path — the maintainer's to run in M3. Isolated behind one
    # uploader so a REST/SWORD backend swap stays local (§3.6).
    doi = _execute(token, server, parent, dataset_root, existing, args)
    common.record_doi(args.dataset, dataverse_doi=doi)
    print(f"  published: {doi} (recorded in dois.json)")
    return 0


def _execute(
    token: str,
    server: str,
    parent: Optional[str],
    dataset_root: Path,
    existing: dict,
    args: argparse.Namespace,
) -> str:
    """Issue the real REST flow. Implemented in M3 against a live token."""
    _ = (token, server, parent, dataset_root, existing, args, json)
    raise NotImplementedError(
        "live Dataverse upload is wired in M3 (needs DATAVERSE_TOKEN + a "
        "test dataverse to validate against). The call plan above is exact; "
        "--dry-run exercises it end-to-end without a host."
    )


def add_parser(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--dataset", required=True, help="dataset id, e.g. tpl-SUIT"
    )
    p.add_argument(
        "--staging-dir",
        default=None,
        help="staging root (default: $LYTEMAPS_STAGING_DIR)",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="print the REST calls; mutate no host",
    )
    p.set_defaults(func=run)

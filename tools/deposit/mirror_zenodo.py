# -*- coding: utf-8 -*-
"""
``deposit mirror-zenodo`` — mirror a staged dataset to Zenodo.

Deposits the identical ``tpl-*`` tree to Zenodo via REST, publishes, and
captures **both** the concrete version DOI and the stable concept DOI into
``dois.json`` (§3.3, §3.6). Idempotent — re-running against an existing
deposition opens a new version rather than duplicating.

Auth-gated. Reads ``ZENODO_TOKEN`` / ``ZENODO_SERVER`` from the environment;
never runs a mutating call without a token. ``--dry-run`` prints the REST
calls and mutates nothing — the real upload is the maintainer's to run (M3).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Optional

from . import common

DEFAULT_SERVER = "https://zenodo.org"

# M4 build inputs, not dataset payload — never uploaded to a host.
_NON_PAYLOAD = {
    "registry.partial.txt",
    "mirror_index.partial.json",
    ".stagelog.json",
}


def _is_payload(path: Path) -> bool:
    return path.is_file() and path.name not in _NON_PAYLOAD


def _credentials() -> tuple[Optional[str], str]:
    token = os.environ.get("ZENODO_TOKEN")
    server = os.environ.get("ZENODO_SERVER", DEFAULT_SERVER).rstrip("/")
    return token, server


def _planned_calls(
    server: str, dataset_root: Path, existing: dict
) -> list[str]:
    files = [p for p in sorted(dataset_root.rglob("*")) if _is_payload(p)]
    calls: list[str] = []
    concept = existing.get("zenodo_concept_doi")
    if concept:
        calls.append(
            f"POST {server}/api/deposit/depositions/<id>/actions/newversion "
            f"(concept {concept})"
        )
    else:
        calls.append(f"POST {server}/api/deposit/depositions (create)")
    for f in files:
        rel = f.relative_to(dataset_root)
        calls.append(
            f"PUT  {server}/api/files/<bucket>/{rel}  (upload)"
        )
    calls.append(
        f"PUT  {server}/api/deposit/depositions/<id> "
        f"(metadata from template_description.json)"
    )
    calls.append(
        f"POST {server}/api/deposit/depositions/<id>/actions/publish"
    )
    return calls


def run(args: argparse.Namespace) -> int:
    token, server = _credentials()
    dataset_root = common.dataset_dir(
        args.dataset, staging=common.staging_dir(args.staging_dir)
    )
    if not (dataset_root / "template_description.json").is_file():
        print(
            f"error: {args.dataset} is not staged under {dataset_root}; "
            f"run `deposit stage` + `deposit checksum` first"
        )
        return 1

    existing = common.load_dois().get(args.dataset, {})
    calls = _planned_calls(server, dataset_root, existing)

    print(f"mirror-zenodo {args.dataset} -> {server}")
    if existing.get("zenodo_concept_doi"):
        print(
            f"  (new version under concept "
            f"{existing['zenodo_concept_doi']})"
        )
    for c in calls:
        print(f"  {c}")

    if args.dry_run:
        print("  [dry-run] no host mutated")
        return 0

    if not token:
        print(
            "  error: ZENODO_TOKEN is unset — refusing to mutate a host "
            "without a credential. Set the token (M3) or use --dry-run."
        )
        return 2

    version_doi, concept_doi = _execute(
        token, server, dataset_root, existing, args
    )
    common.record_doi(
        args.dataset,
        zenodo_doi=version_doi,
        zenodo_concept_doi=concept_doi,
    )
    print(
        f"  published: {version_doi} (concept {concept_doi}) "
        f"recorded in dois.json"
    )
    return 0


def _execute(
    token: str,
    server: str,
    dataset_root: Path,
    existing: dict,
    args: argparse.Namespace,
) -> tuple[str, str]:
    """Issue the real REST flow. Implemented in M3 against a live token."""
    _ = (token, server, dataset_root, existing, args)
    raise NotImplementedError(
        "live Zenodo upload is wired in M3 (needs ZENODO_TOKEN, ideally "
        "against sandbox.zenodo.org first). The call plan above is exact; "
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

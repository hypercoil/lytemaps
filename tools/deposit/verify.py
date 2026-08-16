# -*- coding: utf-8 -*-
"""
``deposit verify`` — round-trip a published dataset against its registry.

For each DOI in ``dois.json`` (Dataverse primary, Zenodo mirror), ``pooch``-
fetches every file named in ``registry.partial.txt`` and re-checksums it
against the recorded sha256. Because this is the *same* ``pooch`` path the
shipped package uses, ``verify`` doubles as an integration test of the host
wiring (§3.1).

Read-only against the hosts (public downloads, no token). Runs once the M3
deposits exist; until a dataset has a DOI, there is nothing to fetch and the
command says so rather than pretending success.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

from . import common


def _load_registry(path: Path) -> dict[str, str]:
    """Map ``relpath -> sha256`` from a ``registry.partial.txt``."""
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        relpath, *hashes = line.split()
        for h in hashes:
            if h.startswith("sha256:"):
                out[relpath] = h.split(":", 1)[1]
    return out


def _doi_url(doi: str, relpath: str) -> str:
    """pooch's DOI pseudo-URL for a single file within a deposit."""
    return f"doi:{doi}/{relpath}"


def _verify_host(
    label: str, doi: str, registry: dict[str, str]
) -> tuple[int, int]:
    """Fetch + re-hash every registry file from one host. Returns (ok, bad)."""
    import pooch  # deferred: only needed on the live path

    ok = bad = 0
    for relpath, expected in registry.items():
        try:
            fetched = pooch.retrieve(
                url=_doi_url(doi, relpath),
                known_hash=f"sha256:{expected}",
                downloader=pooch.DOIDownloader(),
            )
            got = hashlib.sha256(Path(fetched).read_bytes()).hexdigest()
        except Exception as exc:  # noqa: BLE001 — report and continue
            print(f"  FAIL [{label}] {relpath}: {exc}")
            bad += 1
            continue
        if got != expected:
            print(f"  FAIL [{label}] {relpath}: sha256 mismatch")
            bad += 1
        else:
            ok += 1
    return ok, bad


def run(args: argparse.Namespace) -> int:
    dataset_root = common.dataset_dir(
        args.dataset, staging=common.staging_dir(args.staging_dir)
    )
    registry_path = dataset_root / "registry.partial.txt"
    if not registry_path.is_file():
        print(
            f"error: no registry for {args.dataset} at {registry_path}; "
            f"run `deposit checksum` first"
        )
        return 1
    registry = _load_registry(registry_path)

    dois = common.load_dois().get(args.dataset, {})
    host_keys = (
        ("dataverse", "dataverse_doi"),
        ("zenodo", "zenodo_doi"),
    )
    live = [
        (name, dois[key]) for name, key in host_keys if dois.get(key)
    ]
    if not live:
        print(
            f"verify {args.dataset}: no DOIs recorded yet — deposit in M3 "
            f"first ({len(registry)} files staged and checksummed, ready)."
        )
        return 0

    total_bad = 0
    print(
        f"verify {args.dataset}: {len(registry)} files "
        f"x {len(live)} host(s)"
    )
    for label, doi in live:
        ok, bad = _verify_host(label, doi, registry)
        total_bad += bad
        print(f"  {label} ({doi}): {ok} ok, {bad} bad")
    return 1 if total_bad else 0


def add_parser(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--dataset", required=True, help="dataset id, e.g. tpl-SUIT"
    )
    p.add_argument(
        "--staging-dir",
        default=None,
        help="staging root (default: $LYTEMAPS_STAGING_DIR)",
    )
    p.set_defaults(func=run)

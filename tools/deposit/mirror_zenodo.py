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
import json
import os
from pathlib import Path
from typing import Optional

from . import common

DEFAULT_SERVER = "https://zenodo.org"
_HTTP_TIMEOUT = 600  # s; large surface meshes upload slowly

# Descriptor SPDX-ish licence string -> Zenodo licence id (best-effort; an
# unmapped licence is simply left for the maintainer to set on the draft).
_LICENSE_MAP = {
    "MIT": "mit",
    "CC0-1.0": "cc-zero",
    "CC-BY-4.0": "cc-by-4.0",
    "CC-BY-SA-4.0": "cc-by-sa-4.0",
    "BSD-3-Clause": "bsd-3-clause",
    "GPL-3.0": "gpl-3.0",
    "Apache-2.0": "apache-2.0",
}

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

    try:
        version_doi, concept_doi = _execute(
            token, server, dataset_root, existing, args
        )
    except Exception as exc:  # network / host / config — surface cleanly
        print(f"  error: {exc}")
        return 2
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


# --------------------------------------------------------------------------- #
# Live REST flow (M3). Uses ``requests`` (a hard dependency) + the Zenodo     #
# bucket file API. Isolated so a backend swap stays local (§3.6).             #
# --------------------------------------------------------------------------- #

def _api(method: str, url: str, token: str, **kw):
    """One authenticated Zenodo call; raise with the body on failure."""
    import requests

    r = requests.request(
        method, url, headers={"Authorization": f"Bearer {token}"},
        timeout=_HTTP_TIMEOUT, **kw
    )
    if not r.ok:
        raise RuntimeError(
            f"Zenodo {method} {url} -> {r.status_code}: {r.text[:500]}"
        )
    return r.json() if r.content else {}


def _metadata(desc: dict) -> dict:
    authors = desc.get("Authors") or []
    creators = [{"name": a} for a in authors] or [{"name": "lytemaps"}]
    parts = [desc.get("Name") or desc.get("Identifier") or ""]
    refs = desc.get("ReferencesAndLinks") or []
    if refs:
        parts.append("References: " + "; ".join(refs))
    src = desc.get("SourceRepository")
    if src:
        parts.append(f"Source: {src} @ {desc.get('SourceCommit')}")
    md: dict = {
        "title": desc.get("Name") or desc.get("Identifier"),
        "upload_type": "dataset",
        "description": " ".join(p for p in parts if p),
        "creators": creators,
        "access_right": "open",
    }
    lic = _LICENSE_MAP.get(desc.get("License") or "")
    if lic:
        md["license"] = lic
    return md


def _new_version_draft(server: str, token: str, existing: dict) -> dict:
    """Open a fresh draft under the concept and return its deposition."""
    dep_id = existing.get("zenodo_deposition_id")
    if not dep_id:
        concept = existing.get("zenodo_concept_doi")
        found = _api(
            "GET", f"{server}/api/deposit/depositions", token,
            params={"q": f"conceptdoi:{concept}", "size": 1,
                    "sort": "mostrecent"},
        )
        if not found:
            raise RuntimeError(
                f"no Zenodo deposition found for concept {concept}"
            )
        dep_id = found[0]["id"]
    started = _api(
        "POST",
        f"{server}/api/deposit/depositions/{dep_id}/actions/newversion",
        token,
    )
    return _api("GET", started["links"]["latest_draft"], token)


def _execute(
    token: str,
    server: str,
    dataset_root: Path,
    existing: dict,
    args: argparse.Namespace,
) -> tuple[str, str]:
    """Create/version a deposition, sync files, publish; return both DOIs."""
    descriptor = json.loads(
        (dataset_root / "template_description.json").read_text(
            encoding="utf-8"
        )
    )
    payload = [p for p in sorted(dataset_root.rglob("*")) if _is_payload(p)]
    want = {str(p.relative_to(dataset_root)) for p in payload}

    if existing.get("zenodo_concept_doi") or existing.get(
        "zenodo_deposition_id"
    ):
        dep = _new_version_draft(server, token, existing)
        # A new version inherits the prior files; drop any no longer staged
        # (e.g. the ENIGMA meshes removed in the M3 audit).
        for fmeta in _api(
            "GET",
            f"{server}/api/deposit/depositions/{dep['id']}/files", token,
        ):
            if fmeta.get("filename") not in want:
                _api(
                    "DELETE",
                    f"{server}/api/deposit/depositions/{dep['id']}/files/"
                    f"{fmeta['id']}", token,
                )
    else:
        dep = _api(
            "POST", f"{server}/api/deposit/depositions", token, json={}
        )

    dep_id = dep["id"]
    bucket = dep["links"]["bucket"]
    common.record_doi(args.dataset, zenodo_deposition_id=dep_id)

    import requests

    for p in payload:
        rel = str(p.relative_to(dataset_root))
        with open(p, "rb") as fh:
            r = requests.put(
                f"{bucket}/{rel}", data=fh,
                headers={"Authorization": f"Bearer {token}"},
                timeout=_HTTP_TIMEOUT,
            )
        if not r.ok:
            raise RuntimeError(
                f"Zenodo PUT {bucket}/{rel} -> {r.status_code}: {r.text[:300]}"
            )

    _api(
        "PUT", f"{server}/api/deposit/depositions/{dep_id}", token,
        json={"metadata": _metadata(descriptor)},
    )
    published = _api(
        "POST",
        f"{server}/api/deposit/depositions/{dep_id}/actions/publish", token,
    )
    meta = published.get("metadata", {})
    version_doi = published.get("doi") or meta.get("doi")
    concept_doi = published.get("conceptdoi") or meta.get("conceptdoi")
    return version_doi, concept_doi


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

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

# Dataverse's citation block needs a controlled-vocabulary subject and a
# contact e-mail the descriptor does not carry; both are host-account facts
# supplied by the maintainer at push time (env, never committed).
DEFAULT_SUBJECT = "Medicine, Health and Life Sciences"
_HTTP_TIMEOUT = 600  # s; large surface meshes upload slowly

# Harvard Dataverse sits behind a bot-mitigation layer that intercepts the
# default ``python-requests`` User-Agent — the create POST comes back as an
# empty ``202 [text/html]`` from the proxy instead of the JSON API. A named
# UA gets the request through to Dataverse itself. Overridable via env for
# hosts that want a different string.
_USER_AGENT = os.environ.get(
    "DATAVERSE_USER_AGENT", "lytemaps-deposit/1.0"
)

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
    try:
        doi = _execute(token, server, parent, dataset_root, existing, args)
    except Exception as exc:  # network / host / config — surface cleanly
        print(f"  error: {exc}")
        return 2
    common.record_doi(args.dataset, dataverse_doi=doi)
    print(f"  published: {doi} (recorded in dois.json)")
    return 0


# --------------------------------------------------------------------------- #
# Live REST flow (M3). Isolated here so a SWORD/other backend swap stays      #
# local (§3.6). Uses ``requests`` (a hard dependency).                        #
# --------------------------------------------------------------------------- #

def _api(method: str, url: str, token: str, **kw):
    """One authenticated Dataverse call; raise with full context on failure.

    Mutating API calls should never redirect or return an empty body; both
    are surfaced (a redirect usually means a wrong ``DATAVERSE_SERVER`` scheme
    or a login/proxy interception that strips the POST, which is what turns a
    genuine create into an opaque empty 200). Redirects are not followed so
    the ``Location`` is reported rather than silently chased into a GET.
    """
    import requests

    kw.setdefault("allow_redirects", False)
    r = requests.request(
        method, url,
        headers={"X-Dataverse-key": token, "User-Agent": _USER_AGENT},
        timeout=_HTTP_TIMEOUT, **kw
    )
    ct = r.headers.get("Content-Type", "?")
    where = f"{method} {url} -> {r.status_code} [{ct}]"
    if r.is_redirect or 300 <= r.status_code < 400:
        loc = r.headers.get("Location", "?")
        raise RuntimeError(
            f"Dataverse {where}: redirect to {loc}. Check DATAVERSE_SERVER "
            f"(host/scheme) and that the token has API access to the parent."
        )
    if not r.ok:
        raise RuntimeError(f"Dataverse {where}: {r.text[:500]}")
    if not r.content:
        loc = r.headers.get("Location")
        extra = f" Location: {loc}." if loc else ""
        raise RuntimeError(
            f"Dataverse {where}: empty body, expected JSON.{extra} Likely an "
            f"auth/proxy interception or wrong endpoint; if a dataset was "
            f"nonetheless created, delete the draft before retrying."
        )
    try:
        return r.json()
    except ValueError:
        raise RuntimeError(f"Dataverse {where}: non-JSON response: "
                           f"{r.text[:500]}")


def _data(resp: dict, ctx: str):
    """Unwrap Dataverse's ``{status, data}`` envelope with a real message.

    Dataverse reports some failures as HTTP 200 with
    ``{"status":"ERROR","message":...}`` (no ``data`` key), which ``_api``
    does not treat as a transport failure — surface the message instead of a
    bare ``KeyError: 'data'``.
    """
    if isinstance(resp, dict) and resp.get("status") == "ERROR":
        raise RuntimeError(
            f"Dataverse {ctx} rejected: {resp.get('message', resp)}"
        )
    if not isinstance(resp, dict) or "data" not in resp:
        raise RuntimeError(
            f"Dataverse {ctx}: unexpected response "
            f"(no 'data'): {json.dumps(resp)[:500]}"
        )
    return resp["data"]


def _field(name: str, value, klass: str = "primitive", multiple: bool = False):
    return {
        "typeName": name,
        "typeClass": klass,
        "multiple": multiple,
        "value": value,
    }


def _description(desc: dict) -> str:
    parts = [desc.get("Name") or desc.get("Identifier") or ""]
    refs = desc.get("ReferencesAndLinks") or []
    if refs:
        parts.append("References: " + "; ".join(refs))
    src = desc.get("SourceRepository")
    if src:
        parts.append(f"Source: {src} @ {desc.get('SourceCommit')}")
    return " ".join(p for p in parts if p)


def _dataset_version(desc: dict, contact: str) -> dict:
    """Map our descriptor onto a Dataverse ``datasetVersion`` object."""
    authors = desc.get("Authors") or []
    author_val = [
        {"authorName": _field("authorName", a)} for a in authors
    ]
    raw_subject = os.environ.get("DATAVERSE_SUBJECT", DEFAULT_SUBJECT)
    subjects = [s.strip() for s in raw_subject.split(";") if s.strip()]
    fields = [
        _field("title", desc.get("Name") or desc.get("Identifier")),
        _field("author", author_val, "compound", True),
        _field(
            "datasetContact",
            [{"datasetContactEmail": _field("datasetContactEmail", contact)}],
            "compound", True,
        ),
        _field(
            "dsDescription",
            [{"dsDescriptionValue":
              _field("dsDescriptionValue", _description(desc))}],
            "compound", True,
        ),
        _field("subject", subjects, "controlledVocabulary", True),
    ]
    dv: dict = {
        "metadataBlocks": {
            "citation": {"displayName": "Citation Metadata", "fields": fields}
        }
    }
    # HCP-gated deposits publish their acceptance terms as the terms-of-use;
    # everything else carries the plain licence string.
    terms = (
        desc.get("DataUseTerms")
        if desc.get("RequiresAcceptance")
        else desc.get("License")
    )
    if terms:
        dv["termsOfUse"] = terms
    return dv


def _host_files(dataset: dict) -> dict:
    """Map ``relpath -> {id, md5}`` for the dataset's latest version."""
    out: dict = {}
    for fmeta in dataset.get("latestVersion", {}).get("files", []):
        label = fmeta.get("label")
        dirlabel = fmeta.get("directoryLabel", "")
        rel = f"{dirlabel}/{label}" if dirlabel else label
        dfile = fmeta.get("dataFile", {})
        md5 = (dfile.get("checksum") or {}).get("value") or dfile.get("md5")
        out[rel] = {"id": dfile.get("id"), "md5": md5}
    return out


def _upload(server: str, doi: str, token: str, path: Path, rel: str,
            host: dict) -> None:
    """Add ``path`` (or replace it if a same-name file already exists)."""
    parent = str(Path(rel).parent)
    jdata: dict = {}
    if parent not in (".", ""):
        jdata["directoryLabel"] = parent
    cur = host.get(rel)
    with open(path, "rb") as fh:
        files = {"file": (Path(rel).name, fh)}
        data = {"jsonData": json.dumps(jdata)} if jdata else None
        if cur:
            jdata["forceReplace"] = True
            data = {"jsonData": json.dumps(jdata)}
            _api("POST", f"{server}/api/files/{cur['id']}/replace", token,
                 files=files, data=data)
        else:
            _api("POST",
                 f"{server}/api/datasets/:persistentId/add"
                 f"?persistentId={doi}", token, files=files, data=data)


def _execute(
    token: str,
    server: str,
    parent: Optional[str],
    dataset_root: Path,
    existing: dict,
    args: argparse.Namespace,
) -> str:
    """Create/update the dataset, sync files by md5, publish; return DOI."""
    descriptor = json.loads(
        (dataset_root / "template_description.json").read_text(
            encoding="utf-8"
        )
    )
    contact = os.environ.get("DATAVERSE_CONTACT_EMAIL")
    if not contact:
        raise RuntimeError(
            "DATAVERSE_CONTACT_EMAIL is unset — Dataverse requires a dataset "
            "contact e-mail (a host-account fact, not in the descriptor)."
        )

    doi = existing.get("dataverse_doi")
    if doi:
        dataset = _data(
            _api(
                "GET",
                f"{server}/api/datasets/:persistentId?persistentId={doi}",
                token,
            ),
            f"lookup {doi}",
        )
        host = _host_files(dataset)
        _api(
            "PUT",
            f"{server}/api/datasets/:persistentId/versions/:draft"
            f"?persistentId={doi}", token,
            json=_dataset_version(descriptor, contact),
        )
    else:
        created = _data(
            _api(
                "POST", f"{server}/api/dataverses/{parent}/datasets", token,
                json={
                    "datasetVersion": _dataset_version(descriptor, contact)
                },
            ),
            f"create under {parent}",
        )
        doi = created["persistentId"]
        host = {}

    payload = [p for p in sorted(dataset_root.rglob("*")) if _is_payload(p)]
    for p in payload:
        rel = str(p.relative_to(dataset_root))
        md5 = common.dual_hash(p)[1]
        cur = host.get(rel)
        if cur and cur.get("md5") == md5:
            continue  # byte-identical already on host — skip
        _upload(server, doi, token, p, rel, host)

    _api(
        "POST",
        f"{server}/api/datasets/:persistentId/actions/:publish"
        f"?persistentId={doi}&type=major", token,
    )
    return doi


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

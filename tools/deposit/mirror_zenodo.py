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
import collections
import json
import os
from pathlib import Path
from typing import Optional

from . import common

DEFAULT_SERVER = "https://zenodo.org"
_HTTP_TIMEOUT = 600  # s; large surface meshes upload slowly

# Zenodo caps a single record at 100 files. A deposit larger than that (the
# annotation corpus) is mirrored as several records ("shards"); Dataverse, with
# no such cap, still hosts the deposit whole — the shard split is a Zenodo-only
# concern that never touches staging or the Dataverse hierarchy. Assignment is
# append-only and cap-bounded (persisted in dois.json), so a file already
# published in a shard keeps its shard — and thus its per-file DOI — as the
# corpus grows. New files fill the lowest-indexed shard with room, opening new
# shards only when needed; no rehash ever moves a published file.
_ZENODO_MAX_FILES = 100
_SHARD_CAP = 95  # headroom under the hard 100/record limit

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


def _partition(
    relpaths: list[str], existing_map: dict[str, int]
) -> tuple[dict[str, int], dict[int, list[str]]]:
    """Assign ``relpaths`` to shard indices: append-only, <= ``_SHARD_CAP``.

    Frozen assignments win: any relpath already in ``existing_map`` keeps its
    shard, so a published shard's per-file DOIs never change. New relpaths, in
    deterministic (sorted) order, fill the lowest-indexed shard with room,
    opening new shards as needed. A relpath dropped from ``relpaths`` keeps its
    reserved slot in the returned map (so re-adding it lands in the same shard)
    but is absent from the returned shard lists. Returns
    ``(updated_map, {shard: sorted[relpaths]})``.
    """
    shard_map = dict(existing_map)
    fill: collections.Counter = collections.Counter(shard_map.values())
    want = set(relpaths)
    for rel in sorted(want - set(shard_map)):
        shard = 0
        while fill[shard] >= _SHARD_CAP:
            shard += 1
        shard_map[rel] = shard
        fill[shard] += 1
    shards: dict[int, list[str]] = {}
    for rel in sorted(want):
        shards.setdefault(shard_map[rel], []).append(rel)
    return shard_map, shards


def _credentials() -> tuple[Optional[str], str]:
    token = os.environ.get("ZENODO_TOKEN")
    server = os.environ.get("ZENODO_SERVER", DEFAULT_SERVER).rstrip("/")
    return token, server


def _shard_plan(
    server: str, want: list[str], existing: dict
) -> list[str]:
    """Dry-run plan for a >100-file deposit mirrored as shard records."""
    shard_map, shards = _partition(want, existing.get("zenodo_shard_map", {}))
    known = {s["shard"] for s in existing.get("zenodo_shards", [])}
    n = len(shards)
    calls = [
        f"# {n} shard record(s): Zenodo caps 100 files/record; Dataverse "
        f"hosts the deposit whole. Assignment is append-only (frozen).",
        "# a 'newversion' shard already holding these exact bytes is skipped "
        "at execute time (verified against Zenodo) — no redundant version.",
    ]
    for idx in sorted(shards):
        verb = "newversion" if idx in known else "create"
        calls.append(
            f"POST {server}/api/deposit/depositions "
            f"(shard {idx + 1}/{n}: {len(shards[idx])} files, {verb})"
        )
        for rel in shards[idx]:
            calls.append(f"PUT  {server}/api/files/<bucket-{idx}>/{rel}")
        calls.append(
            f"PUT  {server}/api/deposit/depositions/<id-{idx}> (metadata)"
        )
        calls.append(
            f"POST {server}/api/deposit/depositions/<id-{idx}>/actions/publish"
        )
    return calls


def _planned_calls(
    server: str, dataset_root: Path, existing: dict
) -> list[str]:
    files = [p for p in sorted(dataset_root.rglob("*")) if _is_payload(p)]
    want = [str(f.relative_to(dataset_root)) for f in files]
    if len(want) > _ZENODO_MAX_FILES or existing.get("zenodo_shards"):
        return _shard_plan(server, want, existing)

    calls: list[str] = []
    concept = existing.get("zenodo_concept_doi")
    if concept:
        calls.append(
            f"POST {server}/api/deposit/depositions/<id>/actions/newversion "
            f"(concept {concept})"
        )
    else:
        calls.append(f"POST {server}/api/deposit/depositions (create)")
    for rel in want:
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
        records = _execute(token, server, dataset_root, existing, args)
    except Exception as exc:  # network / host / config — surface cleanly
        print(f"  error: {exc}")
        return 2
    # _execute persists every DOI to dois.json as it goes; run() only reports.
    if len(records) == 1 and records[0].get("shard") is None:
        rec = records[0]
        print(
            f"  published: {rec['zenodo_doi']} "
            f"(concept {rec['zenodo_concept_doi']}) recorded in dois.json"
        )
    else:
        prior_doi = {
            s["shard"]: s.get("zenodo_doi")
            for s in existing.get("zenodo_shards", [])
        }
        kept = sum(
            1 for r in records
            if prior_doi.get(r["shard"]) == r.get("zenodo_doi")
        )
        print(
            f"  {len(records)} shard record(s) "
            f"({len(records) - kept} re-versioned, {kept} unchanged):"
        )
        for rec in records:
            tag = (
                " (unchanged, kept)"
                if prior_doi.get(rec["shard"]) == rec.get("zenodo_doi")
                else ""
            )
            print(
                f"    shard {rec['shard'] + 1}/{len(records)}: "
                f"{rec['zenodo_doi']} "
                f"(concept {rec['zenodo_concept_doi']}){tag}"
            )
        print("  recorded in dois.json")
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


def _metadata(desc: dict, title_suffix: Optional[str] = None) -> dict:
    authors = desc.get("Authors") or []
    creators = [{"name": a} for a in authors] or [{"name": "lytemaps"}]
    parts = [desc.get("Name") or desc.get("Identifier") or ""]
    refs = desc.get("ReferencesAndLinks") or []
    if refs:
        parts.append("References: " + "; ".join(refs))
    src = desc.get("SourceRepository")
    if src:
        parts.append(f"Source: {src} @ {desc.get('SourceCommit')}")
    title = desc.get("Name") or desc.get("Identifier")
    if title_suffix:
        title = f"{title} {title_suffix}"
    md: dict = {
        "title": title,
        "upload_type": "dataset",
        "description": " ".join(p for p in parts if p),
        "creators": creators,
        "access_right": "open",
    }
    lic = _LICENSE_MAP.get(desc.get("License") or "")
    if lic:
        md["license"] = lic
    return md


def _resolve_deposition_id(server: str, token: str, existing: dict) -> object:
    """The published deposition id for ``existing`` (direct or via concept)."""
    dep_id = existing.get("zenodo_deposition_id")
    if dep_id:
        return dep_id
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
    return found[0]["id"]


def _new_version_draft(server: str, token: str, existing: dict) -> dict:
    """Open a fresh draft under the concept and return its deposition."""
    dep_id = _resolve_deposition_id(server, token, existing)
    started = _api(
        "POST",
        f"{server}/api/deposit/depositions/{dep_id}/actions/newversion",
        token,
    )
    return _api("GET", started["links"]["latest_draft"], token)


def _local_md5_map(dataset_root: Path) -> dict[str, str]:
    """``relpath -> md5`` for the staged payload.

    Reads the md5 the ``checksum`` step already computed into
    ``mirror_index.partial.json`` (instant, exact); falls back to hashing
    the tree if that sidecar is absent.
    """
    idx = dataset_root / "mirror_index.partial.json"
    if idx.is_file():
        data = json.loads(idx.read_text(encoding="utf-8"))
        return {f["relpath"]: f["md5"] for f in data["files"]}
    return {
        str(p.relative_to(dataset_root)): common.dual_hash(p)[1]
        for p in sorted(dataset_root.rglob("*"))
        if _is_payload(p)
    }


def _published_md5s(server: str, token: str, existing: dict) -> dict[str, str]:
    """``filename -> md5`` for the record published under ``existing``.

    The deposit files API returns a bare md5 hex; the records API prefixes
    it ``md5:``. Strip the prefix so either shape compares cleanly.
    """
    dep_id = _resolve_deposition_id(server, token, existing)
    files = _api(
        "GET", f"{server}/api/deposit/depositions/{dep_id}/files", token
    )
    out: dict[str, str] = {}
    for f in files:
        chk = f.get("checksum") or ""
        if chk.startswith("md5:"):
            chk = chk[4:]
        out[f.get("filename")] = chk
    return out


def _shard_unchanged(
    server: str,
    token: str,
    existing: dict,
    relpaths: list[str],
    local_md5: dict[str, str],
) -> bool:
    """True iff the published record already holds exactly ``relpaths`` with
    byte-identical content, so opening a new version would be a pure no-op.

    Any doubt — nothing published yet, an unreachable record, a filename set
    that differs, or a missing/mismatched md5 — returns False so the shard is
    re-deposited rather than silently skipped.
    """
    if not (
        existing.get("zenodo_concept_doi")
        or existing.get("zenodo_deposition_id")
    ):
        return False
    try:
        published = _published_md5s(server, token, existing)
    except Exception:
        return False
    if set(published) != set(relpaths):
        return False
    for rel in relpaths:
        want = local_md5.get(rel)
        if not want or published.get(rel) != want:
            return False
    return True


def _deposit_one(
    server: str,
    token: str,
    dataset_root: Path,
    relpaths: list[str],
    existing: dict,
    descriptor: dict,
    *,
    title_suffix: Optional[str] = None,
    on_draft=None,
) -> dict:
    """Create/version one Zenodo record holding exactly ``relpaths``.

    ``existing`` carries the prior ``zenodo_concept_doi`` /
    ``zenodo_deposition_id`` for this record (empty on first publish). Files
    inherited from a prior version but no longer wanted are pruned.
    ``on_draft`` (if given) is called with the fresh deposition id before
    uploads, so the caller can persist resume state. Returns ``{zenodo_doi,
    zenodo_concept_doi, zenodo_deposition_id}``.
    """
    want = set(relpaths)
    if existing.get("zenodo_concept_doi") or existing.get(
        "zenodo_deposition_id"
    ):
        dep = _new_version_draft(server, token, existing)
        # A new version inherits the prior files; drop any no longer wanted
        # (e.g. ENIGMA meshes removed in the M3 audit, or a file reassigned).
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
    if on_draft is not None:
        on_draft(dep_id)

    import requests

    for rel in relpaths:
        with open(dataset_root / rel, "rb") as fh:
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
        json={"metadata": _metadata(descriptor, title_suffix)},
    )
    published = _api(
        "POST",
        f"{server}/api/deposit/depositions/{dep_id}/actions/publish", token,
    )
    meta = published.get("metadata", {})
    return {
        "zenodo_deposition_id": dep_id,
        "zenodo_doi": published.get("doi") or meta.get("doi"),
        "zenodo_concept_doi": (
            published.get("conceptdoi") or meta.get("conceptdoi")
        ),
    }


def _execute(
    token: str,
    server: str,
    dataset_root: Path,
    existing: dict,
    args: argparse.Namespace,
) -> list[dict]:
    """Mirror the deposit; return the published record(s), persisting DOIs.

    A deposit within Zenodo's 100-file cap is one record (``shard`` None).
    A larger one is split into shard records by :func:`_partition` — a
    Zenodo-only concern; Dataverse still hosts the deposit whole.
    """
    descriptor = json.loads(
        (dataset_root / "template_description.json").read_text(
            encoding="utf-8"
        )
    )
    payload = [p for p in sorted(dataset_root.rglob("*")) if _is_payload(p)]
    want = [str(p.relative_to(dataset_root)) for p in payload]

    if len(want) <= _ZENODO_MAX_FILES and not existing.get("zenodo_shards"):
        dep = _deposit_one(
            server, token, dataset_root, want, existing, descriptor,
            on_draft=lambda i: common.record_doi(
                args.dataset, zenodo_deposition_id=i
            ),
        )
        common.record_doi(
            args.dataset,
            zenodo_doi=dep["zenodo_doi"],
            zenodo_concept_doi=dep["zenodo_concept_doi"],
            zenodo_deposition_id=dep["zenodo_deposition_id"],
        )
        return [{"shard": None, **dep}]

    shard_map, shards = _partition(
        want, existing.get("zenodo_shard_map", {})
    )
    common.record_doi(args.dataset, zenodo_shard_map=shard_map)
    existing_shards = {
        s["shard"]: s for s in existing.get("zenodo_shards", [])
    }
    local_md5 = _local_md5_map(dataset_root)
    records: list[dict] = []
    for idx in sorted(shards):
        prior = existing_shards.get(idx, {})
        # Skip a shard Zenodo already holds byte-for-byte: re-versioning it
        # would mint a redundant version DOI with identical content. The
        # prior DOIs are carried forward verbatim so hosts.json is unchanged.
        if _shard_unchanged(
            server, token, prior, shards[idx], local_md5
        ):
            records.append(
                {
                    "shard": idx,
                    "zenodo_doi": prior.get("zenodo_doi"),
                    "zenodo_concept_doi": prior.get("zenodo_concept_doi"),
                    "zenodo_deposition_id": prior.get(
                        "zenodo_deposition_id"
                    ),
                }
            )
            continue
        dep = _deposit_one(
            server, token, dataset_root, shards[idx],
            prior, descriptor,
            title_suffix=f"(part {idx + 1}/{len(shards)})",
        )
        records.append({"shard": idx, **dep})
        # Persist after each shard so an interrupted run resumes cleanly.
        common.record_doi(
            args.dataset, zenodo_shards=records, zenodo_shard_map=shard_map
        )
    # Final persist covers the skip path: a shard carried forward via the
    # unchanged-guard appends to ``records`` without depositing, so without
    # this the last skipped shard would never reach dois.json.
    common.record_doi(
        args.dataset, zenodo_shards=records, zenodo_shard_map=shard_map
    )
    return records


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

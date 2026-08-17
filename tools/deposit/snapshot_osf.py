# -*- coding: utf-8 -*-
"""
Phase M0 — snapshot every OSF-hosted lytemaps data file before the OSF
projects retire.

Walks the legacy ``src/lytemaps/datasets/data/osf.json`` index, resolves
each ``[project, file_id]`` pair through the OSF storage API (the same
construction ``utils._osfify_urls`` uses — reused here **before** M5 deletes
it), downloads every file, and writes an immutable, checksummed snapshot:

    $LYTEMAPS_SNAPSHOT_DIR/
        <project>/<relpath>        raw bytes
        MANIFEST.jsonl             one JSON line per file (incl. skips)
        CHECKSUMS.sha256           `sha256␠␠relpath` sidecar

The snapshot lives **outside** the repo tree (large, partly restricted-
adjacent) and is never committed. Only ``MANIFEST.jsonl`` may be archived.

Scope: projects ``4mw3a`` + ``qpjx6``. ``grh4d`` is excluded (D3 —
neuromapsLab-internal-only, never migrated) and recorded as a skipped
manifest entry so the snapshot is self-documenting.

Idempotent / resumable: a file already present with the manifest-recorded
size is re-verified by sha256 (offline, no re-download). ``--offline``
verifies the whole snapshot with zero network.

Usage
-----
    python -m tools.deposit.snapshot_osf --dry-run
    python -m tools.deposit.snapshot_osf                 # full pull
    python -m tools.deposit.snapshot_osf --offline       # re-verify only
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Iterable, Optional

import requests

OSF_API = "https://files.osf.io/v1/resources/{}/providers/osfstorage/{}"
INCLUDE_PROJECTS = ("4mw3a", "qpjx6")
EXCLUDE_PROJECTS = ("grh4d",)  # D3: neuromapsLab-internal-only, not migrated

REPO_ROOT = Path(__file__).resolve().parents[2]
OSF_JSON = (
    REPO_ROOT / "src" / "lytemaps" / "datasets" / "data" / "osf-legacy.json"
)
DEFAULT_SNAPSHOT_DIR = Path("~/.cache/lytemaps-migration/snapshot")

CHUNK = 1 << 16  # 64 KiB


# --------------------------------------------------------------------------- #
# Planning (pure; no network)                                                 #
# --------------------------------------------------------------------------- #

def _atlas_item(relpath: str, info: dict) -> dict:
    project, file_id = info["url"]
    return {
        "project": project,
        "file_id": file_id,
        "relpath": relpath,
        "expected_md5": info.get("md5"),
    }


def _annotation_item(entry: dict) -> Optional[dict]:
    url = entry.get("url")
    if not url or isinstance(url, str):  # malformed / already-resolved
        return None
    project, file_id = url
    relpath = str(Path(entry["rel_path"]) / entry["fname"])
    return {
        "project": project,
        "file_id": file_id,
        "relpath": relpath,
        "expected_md5": entry.get("checksum"),
    }


def build_plan(osf_data: dict) -> list[dict]:
    """Flatten ``osf.json`` into a list of downloadable-file descriptors."""
    plan: list[dict] = []
    for name, data in osf_data.items():
        if name == "annotations":
            continue
        if "url" in data:  # flat atlas (e.g. regfusion)
            plan.append(_atlas_item(f"{name}.tar.gz", data))
        else:  # nested by granularity (civet / fsaverage / fsLR / MNI152)
            for gran, info in data.items():
                plan.append(
                    _atlas_item(
                        f"tpl-{name}_granularity-{gran}.tar.gz", info
                    )
                )
    for entry in osf_data["annotations"]:
        item = _annotation_item(entry)
        if item is not None:
            plan.append(item)
    return plan


def _classify(item: dict) -> Optional[str]:
    """Return a skip reason, or ``None`` if the item is in scope."""
    project = item["project"]
    if project in EXCLUDE_PROJECTS:
        return f"excluded (D3): {project} is neuromapsLab-internal-only"
    if project not in INCLUDE_PROJECTS:
        return f"unexpected project {project!r} (not in migration scope)"
    return None


# --------------------------------------------------------------------------- #
# Hashing / IO                                                                #
# --------------------------------------------------------------------------- #

def _hash_stream(chunks: Iterable[bytes]) -> tuple[int, str, str]:
    md5, sha256, nbytes = hashlib.md5(), hashlib.sha256(), 0
    for chunk in chunks:
        md5.update(chunk)
        sha256.update(chunk)
        nbytes += len(chunk)
    return nbytes, md5.hexdigest(), sha256.hexdigest()


def _hash_file(path: Path) -> tuple[int, str, str]:
    with open(path, "rb") as fh:
        return _hash_stream(iter(lambda: fh.read(CHUNK), b""))


def _download(
    session: requests.Session, item: dict, dest: Path
) -> tuple[int, str, str]:
    url = OSF_API.format(item["project"], item["file_id"])
    resp = session.get(url, stream=True, allow_redirects=True, timeout=120)
    resp.raise_for_status()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    md5, sha256, nbytes = hashlib.md5(), hashlib.sha256(), 0
    with open(tmp, "wb") as fh:
        for chunk in resp.iter_content(CHUNK):
            fh.write(chunk)
            md5.update(chunk)
            sha256.update(chunk)
            nbytes += len(chunk)
    tmp.replace(dest)
    return nbytes, md5.hexdigest(), sha256.hexdigest()


# --------------------------------------------------------------------------- #
# Manifest                                                                    #
# --------------------------------------------------------------------------- #

def _load_manifest(path: Path) -> dict[str, dict]:
    """Map ``project/relpath`` -> record from an existing MANIFEST.jsonl."""
    records: dict[str, dict] = {}
    if not path.is_file():
        return records
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            records[f"{rec['project']}/{rec['relpath']}"] = rec
    return records


def _write_manifest(path: Path, records: Iterable[dict]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
    tmp.replace(path)


def _write_checksums(path: Path, records: Iterable[dict]) -> None:
    lines = [
        f"{rec['sha256']}  {rec['project']}/{rec['relpath']}"
        for rec in records
        if not rec.get("skipped")
    ]
    path.write_text("\n".join(sorted(lines)) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- #
# Driver                                                                      #
# --------------------------------------------------------------------------- #

def run(
    snapshot_dir: Path,
    *,
    dry_run: bool = False,
    offline: bool = False,
    limit: Optional[int] = None,
    delay: float = 0.2,
    verbose: bool = False,
) -> int:
    osf_data = json.loads(OSF_JSON.read_text(encoding="utf-8"))
    plan = build_plan(osf_data)

    included = [it for it in plan if _classify(it) is None]
    skipped = [
        {
            "project": it["project"],
            "file_id": it["file_id"],
            "relpath": it["relpath"],
            "skipped": True,
            "reason": _classify(it),
        }
        for it in plan
        if _classify(it) is not None
    ]

    print(
        f"plan: {len(plan)} files "
        f"({len(included)} in scope, {len(skipped)} skipped)"
    )
    for rec in skipped:
        print(f"  SKIP {rec['project']}/{rec['relpath']}: {rec['reason']}")

    if dry_run:
        for it in included[: limit or len(included)]:
            print(f"  GET  {it['project']}/{it['relpath']}")
        return 0

    if limit is not None:
        included = included[:limit]

    snapshot_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = snapshot_dir / "MANIFEST.jsonl"
    prior = _load_manifest(manifest_path)

    session = requests.Session()
    records: list[dict] = []
    n_fetched = n_verified = n_failed = 0

    for i, item in enumerate(included, 1):
        key = f"{item['project']}/{item['relpath']}"
        dest = snapshot_dir / item["project"] / item["relpath"]
        prev = prior.get(key)

        # resume / offline re-verify: already present at the recorded size
        if prev and dest.is_file() and dest.stat().st_size == prev["bytes"]:
            nbytes, md5, sha256 = _hash_file(dest)
            if sha256 != prev["sha256"]:
                print(f"  FAIL sha256 mismatch on resume: {key}")
                n_failed += 1
                continue
            records.append(prev)
            n_verified += 1
            if verbose:
                print(f"  ok   {key} (verified, no download)")
            continue

        if offline:
            print(f"  MISS {key} (offline; not present in snapshot)")
            n_failed += 1
            continue

        try:
            nbytes, md5, sha256 = _download(session, item, dest)
        except Exception as exc:  # noqa: BLE001 — report and continue
            print(f"  FAIL {key}: {exc}")
            n_failed += 1
            continue

        expected = item.get("expected_md5")
        if expected and md5 != expected:
            print(
                f"  FAIL md5 mismatch {key}: "
                f"got {md5}, osf.json says {expected}"
            )
            n_failed += 1
            continue

        records.append(
            {
                "project": item["project"],
                "file_id": item["file_id"],
                "relpath": item["relpath"],
                "bytes": nbytes,
                "md5": md5,
                "sha256": sha256,
            }
        )
        n_fetched += 1
        if verbose:
            print(f"  got  {key} ({nbytes} bytes) [{i}/{len(included)}]")
        if delay:
            time.sleep(delay)

    all_records = records + skipped
    _write_manifest(manifest_path, all_records)
    _write_checksums(snapshot_dir / "CHECKSUMS.sha256", all_records)

    print(
        f"done: {n_fetched} fetched, {n_verified} verified, "
        f"{n_failed} failed; manifest has {len(records)} data + "
        f"{len(skipped)} skipped entries"
    )
    print(f"snapshot: {snapshot_dir}")
    return 1 if n_failed else 0


def _snapshot_dir(arg: Optional[str]) -> Path:
    raw = arg or os.environ.get("LYTEMAPS_SNAPSHOT_DIR") or str(
        DEFAULT_SNAPSHOT_DIR
    )
    return Path(raw).expanduser()


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(
        prog="snapshot_osf",
        description="M0: snapshot the legacy OSF corpus before it retires.",
    )
    p.add_argument("--snapshot-dir", default=None, help=(
        "target dir (default: $LYTEMAPS_SNAPSHOT_DIR or "
        f"{DEFAULT_SNAPSHOT_DIR})"
    ))
    p.add_argument("--dry-run", action="store_true",
                   help="print the plan; download nothing")
    p.add_argument("--offline", action="store_true",
                   help="re-verify an existing snapshot; no network")
    p.add_argument("--limit", type=int, default=None,
                   help="fetch at most N in-scope files (smoke test)")
    p.add_argument("--delay", type=float, default=0.2,
                   help="polite inter-request delay in seconds")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)

    return run(
        _snapshot_dir(args.snapshot_dir),
        dry_run=args.dry_run,
        offline=args.offline,
        limit=args.limit,
        delay=args.delay,
        verbose=args.verbose,
    )


if __name__ == "__main__":
    sys.exit(main())

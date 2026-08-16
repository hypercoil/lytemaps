# -*- coding: utf-8 -*-
"""
Corpus-level M2 products: unified annotation provenance, ``annotations.json``,
and ``DEDUP_REPORT.md``.

Two ideas here, both following the "generated, never hand-edited" discipline
(§3.3, §6.3):

1. **Unified provenance.** Annotation *sources* carry the same
   ``provenance/<source>.json`` mechanism as templates (author decision):
   :func:`gen_annotation_provenance` emits one stub per source from the
   legacy ``osf.json`` annotation index (Name + Tags + covered spaces are
   derivable now; Authors/refs/comments/demographics stay stubbed as the
   pre-M3 gate). :func:`build_annotations_json` then *aggregates* those
   per-source files + the staged file listing into the corpus index the
   shipped package consumes — ``annotations.json`` is derived, not authored.

2. **Auditability.** :func:`build_dedup_report` folds every dataset's
   ``.stagelog.json`` into one Markdown ledger so each source file is
   accounted for: kept-N, kept-R, or dropped-with-reason (§4.2 — "count in
   == count out + dropped").
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from . import common, stage

# Legacy annotation index (source of the derivable Name/Tags/coverage).
_OSF_JSON = common.REPO_ROOT / "src/lytemaps/datasets/data/osf.json"

# Annotation-source provenance carries the template keys plus these.
ANNOTATION_EXTRA_KEYS = ("Name", "Tags", "Comments", "Demographics")

# neuromapsLab-internal-only OSF project, never migrated (D3).
_RESTRICTED_PROJECTS = {"grh4d"}


# --------------------------------------------------------------------------- #
# 1a. Annotation-source provenance stubs (unified with template provenance)   #
# --------------------------------------------------------------------------- #

def _load_osf_annotations() -> list[dict]:
    doc = json.loads(_OSF_JSON.read_text(encoding="utf-8"))
    return doc.get("annotations", [])


def gen_annotation_provenance(
    prov_dir: Optional[Path] = None,
) -> tuple[list[str], list[str]]:
    """Emit ``provenance/<source>.json`` for every annotation source.

    Derives Name/Tags from the legacy index; stubs the judgment fields
    (Authors/License/ReferencesAndLinks/Comments/Demographics) as the pre-M3
    completion gate. Never clobbers a file that already exists (hand edits
    and the pre-existing ``hypercoil.json`` win). Returns
    ``(written, skipped)`` source lists.
    """
    prov_dir = prov_dir or common.PROVENANCE_DIR
    ann = _load_osf_annotations()
    tags_by_source: dict[str, set[str]] = {}
    allowed: set[str] = set()  # ≥1 map on a non-restricted project
    for item in ann:
        src = item["source"]
        tags_by_source.setdefault(src, set()).update(item.get("tags") or [])
        project = (item.get("url") or [None])[0]
        if project not in _RESTRICTED_PROJECTS:
            allowed.add(src)
    # Drop sources whose every map is on a restricted project (D3: grh4d) —
    # they are never staged, so a provenance stub would misrepresent them.
    tags_by_source = {s: t for s, t in tags_by_source.items() if s in allowed}

    written: list[str] = []
    skipped: list[str] = []
    for src in sorted(tags_by_source):
        path = prov_dir / f"{src}.json"
        if path.is_file():
            skipped.append(src)
            continue
        doc = {
            "Authors": [],
            "License": None,
            "LicenseFile": "LICENSE",
            "ReferencesAndLinks": [],
            "SourceRepository": None,
            "SourceCommit": None,
            # Annotation maps are neuromaps-distributed derived group maps;
            # the acceptance gate is reserved for HCP *mesh geometry* (§6.3),
            # so annotation sources are ungated even when HCP-derived.
            "RequiresAcceptance": False,
            "DataUseTerms": None,
            "Name": src,
            "Tags": sorted(tags_by_source[src]),
            "Comments": None,
            "Demographics": None,
            "_kind": "annotation-source",
            "_status": (
                "TEMPLATE — maintainer completes Authors / "
                "ReferencesAndLinks / Comments / Demographics before M3"
            ),
        }
        path.write_text(
            json.dumps(doc, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        written.append(src)
    return written, skipped


# --------------------------------------------------------------------------- #
# 1b. annotations.json — the generated corpus index (aggregation)             #
# --------------------------------------------------------------------------- #

def _source_of(fname: str) -> str:
    # ``source-<x>_desc-...`` — the leading entity is the provenance source.
    ent = stage.parse_bids_filename(fname)
    return ent["source"]


def _file_format(fname: str) -> str:
    if fname.endswith(".nii.gz"):
        return "volume"
    return "surface"


def build_annotations_json(
    staging_root: Path, dataset: str = "annotations"
) -> dict:
    """Aggregate per-source provenance + staged files into the corpus index.

    Reads the staged ``annotations/`` tree and its ``mirror_index.partial``
    (for sha256), groups by ``source-``, and folds in each source's
    ``provenance/<source>.json`` block. Pure function of on-disk state ⇒
    re-running yields identical bytes.
    """
    root = common.dataset_dir(dataset, staging=staging_root)
    sha_by_rel: dict[str, str] = {}
    idx_path = root / "mirror_index.partial.json"
    if idx_path.is_file():
        idx = json.loads(idx_path.read_text(encoding="utf-8"))
        sha_by_rel = {f["relpath"]: f["sha256"] for f in idx["files"]}

    sources: dict[str, dict] = {}
    for f in sorted(root.rglob("*")):
        if not f.is_file() or f.name in stage._NON_PAYLOAD:
            continue
        rel = str(f.relative_to(root))
        ent = stage.parse_bids_filename(f.name)
        src = ent["source"]
        block = sources.setdefault(src, {"files": []})
        block["files"].append(
            {
                "relpath": rel,
                "desc": ent.get("desc"),
                "space": ent.get("space"),
                "den": ent.get("den"),
                "hemi": ent.get("hemi"),
                "format": _file_format(f.name),
                "sha256": sha_by_rel.get(rel),
            }
        )

    for src in sorted(sources):
        try:
            prov = common.load_provenance(src)
        except FileNotFoundError:
            prov = {}
        meta = {k: prov.get(k) for k in common.PROVENANCE_KEYS}
        for k in ANNOTATION_EXTRA_KEYS:
            meta[k] = prov.get(k)
        sources[src] = {
            **meta,
            "files": sorted(sources[src]["files"], key=lambda r: r["relpath"]),
        }

    return {
        "_schema": (
            "sources -> {Authors, License, ReferencesAndLinks, Tags, "
            "Comments, Demographics, RequiresAcceptance, files:[{relpath, "
            "desc, space, den, hemi, format, sha256}]}"
        ),
        "_generated_from": "provenance/<source>.json + staged annotations/",
        "sources": {s: sources[s] for s in sorted(sources)},
    }


def write_annotations_json(staging_root: Path, out_path: Path) -> int:
    doc = build_annotations_json(staging_root)
    out_path.write_text(
        json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return sum(len(b["files"]) for b in doc["sources"].values())


# --------------------------------------------------------------------------- #
# 2. DEDUP_REPORT.md — every source file accounted for                        #
# --------------------------------------------------------------------------- #

def _read_stagelogs(staging_root: Path) -> list[dict]:
    logs = []
    for f in sorted(staging_root.glob(f"*/{stage.STAGELOG}")):
        logs.append(json.loads(f.read_text(encoding="utf-8")))
    return logs


def build_dedup_report(staging_root: Path) -> str:
    """Render the §4.2 audit ledger from every dataset's ``.stagelog.json``."""
    logs = _read_stagelogs(staging_root)
    lines: list[str] = []
    lines.append("# M2 staging — dedup / classification report")
    lines.append("")
    lines.append(
        "Generated from each dataset's `.stagelog.json`. Every source file "
        "is accounted for: kept net-new (**N**), kept redundancy (**R**), "
        "or **dropped** with a reason (§4.2). `N` = mirror is the only API "
        "host; `R` = templateflow also serves it, kept `desc-`-tagged for "
        "outage survival."
    )
    lines.append("")

    # Summary table.
    lines.append("## Summary")
    lines.append("")
    lines.append("| Dataset | Staged N | Staged R | Dropped | Passes |")
    lines.append("| --- | ---: | ---: | ---: | --- |")
    tot_n = tot_r = tot_d = 0
    for log in logs:
        n = r = d = 0
        for pname, p in log["passes"].items():
            for s in p["staged"]:
                if s["class"] == "N":
                    n += 1
                else:
                    r += 1
            d += len(p["dropped"])
        tot_n += n
        tot_r += r
        tot_d += d
        passes = ", ".join(sorted(log["passes"]))
        lines.append(
            f"| `{log['dataset']}` | {n} | {r} | {d} | {passes} |"
        )
    lines.append(
        f"| **total** | **{tot_n}** | **{tot_r}** | **{tot_d}** | |"
    )
    lines.append("")
    lines.append(
        f"**Reconciliation:** {tot_n + tot_r} staged + {tot_d} dropped "
        f"= {tot_n + tot_r + tot_d} source files classified."
    )
    lines.append("")

    # Flagged notes (e.g. inferred surface-type suffixes).
    flags = []
    for log in logs:
        for pname, p in log["passes"].items():
            for s in p["staged"]:
                if s.get("note"):
                    flags.append((log["dataset"], s["relpath"], s["note"]))
    if flags:
        lines.append("## Flags (maintainer review before M3)")
        lines.append("")
        for ds, rel, note in flags:
            lines.append(f"- `{ds}` / `{rel}` — {note}")
        lines.append("")

    # Per-dataset detail.
    lines.append("## Detail")
    lines.append("")
    for log in logs:
        lines.append(f"### `{log['dataset']}`")
        lines.append("")
        for pname in sorted(log["passes"]):
            p = log["passes"][pname]
            lines.append(f"**pass `{pname}`**")
            lines.append("")
            for s in sorted(p["staged"], key=lambda x: x["relpath"]):
                lines.append(
                    f"- `{s['class']}` `{s['relpath']}`  ← `{s['source']}`"
                )
            for dd in sorted(p["dropped"], key=lambda x: x["source"]):
                lines.append(
                    f"- `drop` `{dd['source']}` — {dd['reason']}"
                )
            lines.append("")
    return "\n".join(lines) + "\n"


def write_dedup_report(staging_root: Path, out_path: Path) -> None:
    out_path.write_text(build_dedup_report(staging_root), encoding="utf-8")

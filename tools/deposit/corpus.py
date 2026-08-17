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
import re
from pathlib import Path
from typing import Optional

from . import common, stage

# Legacy annotation index (source of the derivable Name/Tags/coverage).
_OSF_JSON = common.REPO_ROOT / "src/lytemaps/datasets/data/osf-legacy.json"

# Vendored authoritative citation metadata (see vendor/README.md). The
# generator *derives* per-source provenance from these — Authors from the
# bib, References/Demographics/Licence from the meta — never hand-authored.
_VENDOR = common.DEPOSIT_DIR / "vendor"
_NEUROMAPS_META = _VENDOR / "neuromaps_meta.json"
_NEUROMAPS_BIB = _VENDOR / "neuromaps.bib"

# Annotation-source provenance carries the template keys plus these.
ANNOTATION_EXTRA_KEYS = ("Name", "Tags", "Comments", "Demographics")

# _status marker on a file the generator owns (safe to refresh in place).
_GEN_MARK = "GENERATED from neuromaps"

# neuromapsLab-internal-only OSF project, never migrated (D3).
_RESTRICTED_PROJECTS = {"grh4d"}


# --------------------------------------------------------------------------- #
# 1a. Annotation-source provenance stubs (unified with template provenance)   #
# --------------------------------------------------------------------------- #

def _load_osf_annotations() -> list[dict]:
    doc = json.loads(_OSF_JSON.read_text(encoding="utf-8"))
    return doc.get("annotations", [])


# TeX accent command -> Unicode combining mark, and standalone TeX letters.
_TEX_COMBINING = {
    '"': "\u0308", "'": "\u0301", "`": "\u0300", "^": "\u0302",
    "~": "\u0303", "=": "\u0304", ".": "\u0307", "v": "\u030c",
    "u": "\u0306", "c": "\u0327", "H": "\u030b", "r": "\u030a",
    "k": "\u0328",
}
_TEX_LETTERS = {
    "ss": "ß", "aa": "å", "AA": "Å", "ae": "æ", "AE": "Æ",
    "oe": "œ", "OE": "Œ", "o": "ø", "O": "Ø", "l": "ł", "L": "Ł",
    "i": "ı", "j": "ȷ",
}


def _detex(s: str) -> str:
    """Render common BibTeX accent/letter escapes to Unicode; strip braces."""
    import unicodedata

    def _acc(m: "re.Match") -> str:
        base = m.group(2) + _TEX_COMBINING[m.group(1)]
        return unicodedata.normalize("NFC", base)

    # \"o  \"{o}  \v{S}  \v S  ->  accented letter
    s = re.sub(r"\\([\"'`^~=.vucHrk])\s*\{?([A-Za-z])\}?", _acc, s)
    for k in sorted(_TEX_LETTERS, key=len, reverse=True):
        for form in ("{\\%s}" % k, "\\%s{}" % k, "\\%s " % k, "\\%s" % k):
            s = s.replace(form, _TEX_LETTERS[k])
    s = s.replace("{", "").replace("}", "").replace("\\", "")
    return " ".join(s.split())


def _bib_field(entry: str, field: str) -> Optional[str]:
    """Return a brace-delimited field's raw body, brace-balanced."""
    m = re.search(rf"\b{field}\s*=\s*", entry)
    if not m or m.end() >= len(entry) or entry[m.end()] != "{":
        return None
    depth = 0
    for j in range(m.end(), len(entry)):
        if entry[j] == "{":
            depth += 1
        elif entry[j] == "}":
            depth -= 1
            if depth == 0:
                return entry[m.end() + 1:j]
    return None


def _parse_bib(text: str) -> dict[str, list[str]]:
    """Map bibkey -> ``["Family, Given", …]`` from a BibTeX file.

    Brace-balanced field extraction handles multi-level nesting (e.g.
    ``{\\v{S}tefan}``); accents render to Unicode. ``and others`` is preserved
    verbatim so a truncated author list stays honest.
    """
    out: dict[str, list[str]] = {}
    for entry in re.split(r"(?=@\w+\s*\{)", text):
        km = re.match(r"@\w+\s*\{([^,]+),", entry)
        if not km:
            continue
        raw = _bib_field(entry, "author")
        if raw is None:
            continue
        names = [
            _detex(a) for a in re.split(r"\s+and\s+", raw) if a.strip()
        ]
        out[km.group(1).strip()] = names
    return out


def _load_neuromaps_meta() -> dict[str, list[dict]]:
    if not _NEUROMAPS_META.is_file():
        return {}
    doc = json.loads(_NEUROMAPS_META.read_text(encoding="utf-8"))
    by_src: dict[str, list[dict]] = {}
    for e in doc.get("annotations", []):
        by_src.setdefault(e["annot"]["source"], []).append(e)
    return by_src


def _derive_source(
    entries: list[dict], bib: dict[str, list[str]]
) -> dict:
    """Aggregate a source's neuromaps entries into provenance fields."""
    refs: list[str] = []
    descs: list[str] = []
    primary_keys: list[str] = []
    demo: Optional[dict] = None
    lic: Optional[dict] = None
    for e in entries:
        fd = e.get("full_desc")
        if fd and fd not in descs:
            descs.append(fd)
        for kind in ("primary", "secondary"):
            for r in (e.get("refs") or {}).get(kind, []):
                cite = (r.get("citation") or "").strip()
                if cite and cite not in refs:
                    refs.append(cite)
                bk = (r.get("bibkey") or "").strip()
                if kind == "primary" and bk and bk not in primary_keys:
                    primary_keys.append(bk)
        if demo is None and e.get("demographics"):
            demo = e["demographics"]
        if lic is None and e.get("license"):
            lic = e["license"]
    # Authors: from the first resolvable primary citation (mixing author
    # lists across distinct papers would misattribute).
    authors: list[str] = []
    for bk in primary_keys:
        if bib.get(bk):
            authors = bib[bk]
            break
    return {
        "Authors": authors,
        "ReferencesAndLinks": refs,
        "Comments": "; ".join(descs) or None,
        "Demographics": demo,
        "License": (lic or {}).get("type"),
        "_LicenseURL": (lic or {}).get("url"),
        "_bibkeys": primary_keys,
    }


def gen_annotation_provenance(
    prov_dir: Optional[Path] = None,
) -> tuple[list[str], list[str]]:
    """Emit/refresh ``provenance/<source>.json`` for every annotation source.

    Derives Authors/References/Demographics/Licence from the vendored
    neuromaps metadata (``vendor/``) and Name/Tags from the legacy index —
    nothing is hand-authored. Files the generator owns (``_status`` marked
    ``GENERATED from neuromaps``) are refreshed in place; any hand-authored
    file (e.g. ``hypercoil.json``, or one a maintainer has edited) is left
    untouched. A source absent from the vendored metadata is written as a
    field-stub (the pre-M3 completion gate). Returns ``(written, skipped)``.
    """
    prov_dir = prov_dir or common.PROVENANCE_DIR
    ann = _load_osf_annotations()
    meta = _load_neuromaps_meta()
    bib = _parse_bib(
        _NEUROMAPS_BIB.read_text(encoding="utf-8")
        if _NEUROMAPS_BIB.is_file()
        else ""
    )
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
        # Preserve any hand-authored file; only refresh files we generated.
        if path.is_file():
            cur = json.loads(path.read_text(encoding="utf-8"))
            if _GEN_MARK not in (cur.get("_status") or ""):
                skipped.append(src)
                continue

        entries = meta.get(src)
        derived = (
            _derive_source(entries, bib)
            if entries
            else {"Authors": [], "ReferencesAndLinks": [], "Comments": None,
                  "Demographics": None, "License": None, "_LicenseURL": None,
                  "_bibkeys": []}
        )
        status = (
            f"{_GEN_MARK} meta.json + neuromaps.bib "
            f"(bibkeys: {', '.join(derived['_bibkeys']) or 'none'})"
            if entries
            else "TEMPLATE — no neuromaps metadata; maintainer completes "
                 "Authors / ReferencesAndLinks before M3"
        )
        doc = {
            "Authors": derived["Authors"],
            "License": derived["License"],
            "LicenseFile": "LICENSE",
            "ReferencesAndLinks": derived["ReferencesAndLinks"],
            "SourceRepository": None,
            "SourceCommit": None,
            # Annotation maps are neuromaps-distributed derived group maps;
            # the acceptance gate is reserved for HCP *mesh geometry* (§6.3),
            # so annotation sources are ungated even when HCP-derived.
            "RequiresAcceptance": False,
            "DataUseTerms": None,
            "Name": src,
            "Tags": sorted(tags_by_source[src]),
            "Comments": derived["Comments"],
            "Demographics": derived["Demographics"],
            "_LicenseURL": derived["_LicenseURL"],
            "_kind": "annotation-source",
            "_status": status,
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

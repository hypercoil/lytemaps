# -*- coding: utf-8 -*-
"""The mirror backend: Dataverse + Zenodo, keyed by the in-package index.

This is the shipped replacement for the retired OSF backend and a
structural twin of :mod:`lytemaps.datasets.templateflow`. It answers
"do you have this resource?" *offline* from the committed
``data/mirror_index.json`` and, only on an actual fetch, resolves each
file through ``pooch``'s DOI downloader against the hosts recorded in
``data/hosts.json``.

Two committed artefacts (baked by ``tools/deposit build-index``, M4)
drive it:

* ``mirror_index.json`` — a flat ``files:[{dataset, relpath, entities,
  suffix, extension, bytes, md5, sha256}]`` list. :func:`try_match`
  filters it by canonical :mod:`lytemaps.entities` with no network.
* ``hosts.json`` — ``dataset -> {dataverse_doi, zenodo_doi, …}``. A
  whole deposit resolves under one ``zenodo_doi``; the sharded
  ``annotations`` deposit resolves per file via ``zenodo_shards`` +
  ``zenodo_shard_map``. ``dataverse_doi`` is tried first when present.

The backend shares :class:`~lytemaps.datasets.templateflow.MatchResult`
with the templateflow adapter so the unified fetcher
(:mod:`lytemaps.datasets.fetch`) can treat both symmetrically.
"""
from __future__ import annotations

import json
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from typing import Any, Mapping

import pooch

from .templateflow import MatchResult
from .utils import get_data_dir

__all__ = [
    "MatchResult",
    "fetch",
    "fetch_file",
    "try_match",
]


# ---------------------------------------------------------------------------
# Packaged index / host tables (loaded once, offline)
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1)
def _index() -> list[dict[str, Any]]:
    """The flat file index from the committed ``mirror_index.json``."""
    fn = files("lytemaps").joinpath("datasets/data/mirror_index.json")
    return json.loads(fn.read_text(encoding="utf-8"))["files"]


@lru_cache(maxsize=1)
def _hosts() -> dict[str, dict[str, Any]]:
    """The ``dataset -> host resolution`` table from ``hosts.json``."""
    fn = files("lytemaps").joinpath("datasets/data/hosts.json")
    return json.loads(fn.read_text(encoding="utf-8"))["hosts"]


@lru_cache(maxsize=1)
def _by_dataset_relpath() -> dict[tuple[str, str], dict[str, Any]]:
    """``(dataset, relpath) -> record`` view for direct fetches."""
    return {(r["dataset"], r["relpath"]): r for r in _index()}


# ---------------------------------------------------------------------------
# Offline matching
# ---------------------------------------------------------------------------


def _matches(record: Mapping[str, Any], query: Mapping[str, Any]) -> bool:
    """Does one index ``record`` satisfy every constraint in ``query``?

    Each non-``None`` query entity must equal the record's value for the
    same canonical key (``suffix`` / ``extension`` live at the record top
    level, everything else under ``entities``). Values are compared as
    strings so an ``int`` ``resolution`` matches its filename token.
    """
    entities = record["entities"]
    for key, value in query.items():
        if value is None:
            continue
        if key == "suffix":
            have = record.get("suffix")
        elif key == "extension":
            have = record.get("extension")
        else:
            have = entities.get(key)
        if have is None or str(have) != str(value):
            return False
    return True


def _match_records(query: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every index record satisfying ``query`` (offline)."""
    return [r for r in _index() if _matches(r, query)]


def try_match(query: Mapping[str, Any]) -> MatchResult:
    """Ask the mirror "do you index files matching this?" — offline.

    Filters the committed ``mirror_index.json`` by the canonical query
    entities. No network traffic; the returned paths are the matching
    *relpaths* (not-yet-downloaded), enough for the unified fetcher to
    report a match and then call :func:`fetch`.
    """
    records = _match_records(query)
    if not records:
        return MatchResult(found=False)
    return MatchResult(
        found=True,
        paths=tuple(Path(r["relpath"]) for r in records),
    )


# ---------------------------------------------------------------------------
# DOI resolution + download
# ---------------------------------------------------------------------------


def _resolve_dois(dataset: str, relpath: str) -> list[str]:
    """The DOIs to try, in order (Dataverse first, then Zenodo).

    A sharded deposit (``annotations``) resolves the per-file Zenodo DOI
    through ``zenodo_shard_map``; every other deposit resolves whole.
    ``None`` hosts (e.g. Dataverse while Harvard's API is down) are
    dropped, so the list is Zenodo-only until Dataverse is restored.
    """
    host = _hosts()[dataset]
    dois: list[str | None] = [host.get("dataverse_doi")]
    shards = host.get("zenodo_shards")
    if shards:
        shard = host["zenodo_shard_map"][relpath]
        by_shard = {s["shard"]: s.get("zenodo_doi") for s in shards}
        dois.append(by_shard.get(shard))
    else:
        dois.append(host.get("zenodo_doi"))
    return [d for d in dois if d]


def fetch_file(dataset: str, relpath: str, *, verbose: int = 1) -> Path:
    """Fetch one deposited file by ``(dataset, relpath)``, caching it.

    Resolves the file's DOIs (Dataverse → Zenodo) and downloads via
    ``pooch``'s DOI downloader, verifying the committed sha256. Cached
    under ``<data_dir>/<dataset>/<relpath>`` (``data_dir`` obeys
    ``$NEUROMAPS_DATA`` for cache-hit continuity), so a second call is a
    no-op. This is the primitive the legacy per-file fetchers
    (:mod:`~lytemaps.datasets.atlases`,
    :mod:`~lytemaps.datasets.annotations`) build on.

    Raises
    ------
    FileNotFoundError
        If ``(dataset, relpath)`` is not in the index.
    RuntimeError
        If every resolved DOI fails to serve the file.
    """
    record = _by_dataset_relpath().get((dataset, relpath))
    if record is None:
        raise FileNotFoundError(
            f"{dataset}/{relpath} is not in the lytemaps mirror index."
        )
    dois = _resolve_dois(dataset, relpath)
    if not dois:
        raise RuntimeError(
            f"No host DOI recorded for {dataset}/{relpath}; the deposit "
            f"ledger has neither a Dataverse nor a Zenodo DOI."
        )
    known_hash = f"sha256:{record['sha256']}"
    path = Path(get_data_dir()) / dataset
    downloader = pooch.DOIDownloader(progressbar=verbose > 1)
    last: Exception | None = None
    for doi in dois:
        try:
            out = pooch.retrieve(
                url=f"doi:{doi}/{relpath}",
                known_hash=known_hash,
                fname=relpath,
                path=path,
                downloader=downloader,
            )
            return Path(out)
        except Exception as exc:  # try the next host in the chain
            last = exc
    raise RuntimeError(
        f"Could not fetch {dataset}/{relpath} from any host "
        f"(tried DOIs: {', '.join(dois)}). Last error: {last}"
    ) from last


def fetch(query: Mapping[str, Any], *, verbose: int = 1) -> list[Path]:
    """Resolve a query against the mirror, downloading matching files.

    The unified-fetcher entry point: filters the index offline, then
    fetches each match via :func:`fetch_file`. Always returns a list
    (even for a single match); the unified fetcher collapses the shape.

    Raises
    ------
    FileNotFoundError
        If the mirror index has no match for ``query``.
    """
    records = _match_records(query)
    if not records:
        raise FileNotFoundError(
            f"No mirror-indexed file matches query {dict(query)}."
        )
    return [
        fetch_file(r["dataset"], r["relpath"], verbose=verbose)
        for r in records
    ]

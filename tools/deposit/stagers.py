# -*- coding: utf-8 -*-
"""
Per-dataset copy/rename transforms for M2 (the ``stage`` engine room).

Each *pass* (``(dataset, pass_name)``) is a callable
``(source: Path, dataset_root: Path) -> StageResult`` that copies bytes
from one lineage into ``<staging>/<dataset>/`` under canonical BIDS names
(D4 labelling), drops duplicate formats (§6.4), and records every decision
so ``DEDUP_REPORT.md`` can account for each source file (kept-N / kept-R /
dropped). A dataset with more than one lineage (``tpl-fsLR`` = neuromaps-OSF
redundancy + hcp MSMAll deltas + ENIGMA conte69) is several passes that
append to the same tree; the descriptor is emitted once, after all passes.

Byte-preserving: files are copied verbatim (``shutil.copyfile``), never
re-encoded, so the md5-vs-M0-MANIFEST parity check (§4.2 / G1) holds for
every migrated OSF resource.

Class labels in the report:
- ``N``  net-new — the mirror is the only API host for this surface.
- ``R``  redundancy — templateflow serves it too; kept for outage survival,
         ``desc-``-tagged so it cannot collide with the templateflow path.
"""

from __future__ import annotations

import shutil
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

# --------------------------------------------------------------------------- #
# Vocabulary maps                                                             #
# --------------------------------------------------------------------------- #

HEMI = {"lh": "L", "rh": "R", "L": "L", "R": "R"}

# ENIGMA fsaverage-family surfaces carry no density in their filename; the
# vertex count fixes it unambiguously (verified against the snapshot).
ENIGMA_DEN = {163842: "164k", 40962: "41k", 32492: "32k", 10242: "10k"}

# M3 geometry audit of the ENIGMA fsaverage-family plotting meshes (Δmax vs
# the shipped fsaverage surfaces, both hemispheres, verified against the
# snapshot):
#   fsa  (164k) == shipped white  (Δ=0)  -> pure redundancy, dropped
#   fsa5 (10k)  == shipped pial   (Δ=0)  -> pure redundancy, dropped
#   fsa6 (41k)  matches nothing (~61 mm off even de-centred). Rendered in the
#               hypercoil viz engine: a genuinely folded pial-family cortical
#               surface (radial-fold cv=0.318 ≈ pial 0.322, not inflated/
#               sphere), but a geometrically distinct brain uniformly shrunk
#               to ~0.6× (hemi area ~27k mm² vs ~77k; 22.5 mm median residual
#               after best-fit similarity onto fsaverage pial). Kept
#               desc-enigma pial — fold-type is pial; the scale is an ENIGMA
#               source anomaly, flagged for downstream awareness.
# conte69-32k is unambiguously the fsLR-32k midthickness (matching vertex
# count) and stages into tpl-fsLR. The fsa5+subcortex composite is a
# redundant plotting mesh (fsa5 pial cortex Δ=0 + subcortex, concatenated)
# and is dropped; only the standalone subcortex (sctx) is net-new.
ENIGMA_CORTICAL_SUFFIX = "pial"  # fold-family confirmed for the fsa6 mesh
_SUFFIX_INFERRED = (
    "pial-family fold structure confirmed by rendering (cv=0.318); geometry "
    "is a distinct brain at ~0.6× scale (hemi area ~27k mm² vs ~77k), not the "
    "canonical fsaverage pial — ENIGMA source scaling anomaly"
)

# Payload we never carry: licences/readmes/scenes/masks are not geometry.
_DROP_NAMES = {"README.md", "README", "COPYING", "LICENSE", ".DS_Store"}
_DROP_SUFFIX = {".md", ".scene", ".spec", ".border", ".csv"}


# --------------------------------------------------------------------------- #
# Result types                                                                #
# --------------------------------------------------------------------------- #

@dataclass
class Staged:
    """One file copied into the staging tree."""

    relpath: str
    source: str
    cls: str          # "N" | "R"
    note: str = ""


@dataclass
class Dropped:
    """One source file deliberately not carried forward."""

    source: str
    reason: str


@dataclass
class StageResult:
    staged: list[Staged] = field(default_factory=list)
    dropped: list[Dropped] = field(default_factory=list)


class _Bin:
    """A staging bin: copies bytes into ``dataset_root`` and records."""

    def __init__(self, dataset_root: Path) -> None:
        self.root = dataset_root
        self.result = StageResult()

    def copy(
        self,
        src: Path,
        relpath: str,
        *,
        source: str,
        cls: str,
        note: str = "",
    ) -> None:
        dst = self.root / relpath
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        self.result.staged.append(Staged(relpath, source, cls, note))

    def drop(self, source: str, reason: str) -> None:
        self.result.dropped.append(Dropped(source, reason))


# --------------------------------------------------------------------------- #
# Tar helpers (OSF template lineage)                                          #
# --------------------------------------------------------------------------- #

def _extract(tarball: Path) -> Path:
    """Safely extract a ``.tar.gz`` to a fresh temp dir; return that dir."""
    tmp = Path(tempfile.mkdtemp(prefix="lm-untar-"))
    with tarfile.open(tarball, "r:gz") as tf:
        for m in tf.getmembers():
            parts = Path(m.name).parts
            if m.name.startswith("/") or ".." in parts:
                raise ValueError(f"unsafe tar member {m.name!r} in {tarball}")
        try:
            tf.extractall(tmp, filter="data")  # py>=3.12
        except TypeError:
            tf.extractall(tmp)  # noqa: S202 - members validated above
    return tmp


def _is_payload(name: str) -> bool:
    if name in _DROP_NAMES:
        return False
    return not any(name.endswith(s) for s in _DROP_SUFFIX)


def _stage_osf_tarballs(
    source: Path,
    dataset_root: Path,
    tarballs: list[str],
    member_dir: str,
    cls: str,
) -> StageResult:
    """Unpack OSF template tarballs; carry the already-BIDS-named payload.

    The OSF tarballs already hold canonical ``tpl-*`` filenames under
    ``atlases/<space>/`` — the transform is unpack, filter, flatten. Bytes
    are preserved verbatim.
    """
    bin_ = _Bin(dataset_root)
    for tb in tarballs:
        ex = _extract(source / tb)
        base = ex / member_dir
        for f in sorted(base.iterdir()):
            if not f.is_file():
                continue
            src_label = f"{tb}:{member_dir}/{f.name}"
            if not _is_payload(f.name):
                bin_.drop(src_label, "non-payload (licence/readme)")
                continue
            bin_.copy(f, f.name, source=src_label, cls=cls)
        shutil.rmtree(ex, ignore_errors=True)
    return bin_.result


# --------------------------------------------------------------------------- #
# OSF template datasets (redundancy + civet/regfusion sole-host)              #
# --------------------------------------------------------------------------- #

def stage_civet(source: Path, dataset_root: Path) -> StageResult:
    return _stage_osf_tarballs(
        source,
        dataset_root,
        ["tpl-civet_granularity-41k.tar.gz",
         "tpl-civet_granularity-164k.tar.gz"],
        "atlases/civet",
        cls="N",  # not in templateflow — we are the only host (§2.1)
    )


def stage_fsaverage_osf(source: Path, dataset_root: Path) -> StageResult:
    return _stage_osf_tarballs(
        source,
        dataset_root,
        [f"tpl-fsaverage_granularity-{d}.tar.gz"
         for d in ("3k", "10k", "41k", "164k")],
        "atlases/fsaverage",
        cls="R",
    )


def stage_fslr_osf(source: Path, dataset_root: Path) -> StageResult:
    return _stage_osf_tarballs(
        source,
        dataset_root,
        [f"tpl-fsLR_granularity-{d}.tar.gz"
         for d in ("4k", "8k", "32k", "164k")],
        "atlases/fsLR",
        cls="R",
    )


def stage_mni152_osf(source: Path, dataset_root: Path) -> StageResult:
    return _stage_osf_tarballs(
        source,
        dataset_root,
        [f"tpl-MNI152_granularity-{d}.tar.gz"
         for d in ("1mm", "2mm", "3mm")],
        "atlases/MNI152",
        cls="R",
    )


def stage_regfusion(source: Path, dataset_root: Path) -> StageResult:
    return _stage_osf_tarballs(
        source,
        dataset_root,
        ["regfusion.tar.gz"],
        "atlases/regfusion",
        cls="N",  # registration-fusion warps: not in templateflow
    )


# --------------------------------------------------------------------------- #
# Annotation corpus (per-file OSF resources, already BIDS-named)              #
# --------------------------------------------------------------------------- #

def _stage_flat_leaves(
    source: Path,
    dataset_root: Path,
    predicate: Callable[[str], bool],
) -> StageResult:
    """Copy every file whose *basename* matches ``predicate`` flat.

    Annotation files already carry canonical leaf names
    (``source-X_desc-Y_space-Z_..._feature.func.gii``) — the transform is a
    verbatim flatten, so bytes (and thus md5) equal the M0 snapshot.
    """
    bin_ = _Bin(dataset_root)
    for f in sorted(source.rglob("*")):
        if not f.is_file() or not predicate(f.name):
            continue
        rel = f.relative_to(source)
        bin_.copy(f, f.name, source=str(rel), cls="N")
    return bin_.result


def stage_annotations_osf(source: Path, dataset_root: Path) -> StageResult:
    def is_annotation(name: str) -> bool:
        return name.startswith("source-") and (
            name.endswith("_feature.func.gii")
            or name.endswith("_feature.nii.gz")
        )

    return _stage_flat_leaves(source, dataset_root, is_annotation)


def stage_annotations_hypercoil(
    source: Path, dataset_root: Path
) -> StageResult:
    def is_rgba(name: str) -> bool:
        return name.startswith("source-hypercoil") and name.endswith(
            "_rgba.gii"
        )

    return _stage_flat_leaves(source, dataset_root, is_rgba)


# --------------------------------------------------------------------------- #
# neurocore net-new geometry                                                  #
# --------------------------------------------------------------------------- #

def stage_suit(source: Path, dataset_root: Path) -> StageResult:
    """SUITPy cerebellar surfaces. Whole-cerebellum → no hemi entity."""
    bin_ = _Bin(dataset_root)
    spaces = ("SUIT", "SPM", "FSL", "MNISymC")
    for kind, suffix in (("PIAL", "pial"), ("WHITE", "white")):
        for sp in spaces:
            src = source / f"{kind}_{sp}.surf.gii"
            rel = f"tpl-SUIT_space-{sp}_{suffix}.surf.gii"
            bin_.copy(src, rel, source=f"SUITPy/{src.name}", cls="N")
    # FLAT is redundancy vs templateflow's tpl-SUIT_flat; keep, desc-tagged.
    bin_.copy(
        source / "FLAT.surf.gii",
        "tpl-SUIT_desc-suitpy_flat.surf.gii",
        source="SUITPy/FLAT.surf.gii",
        cls="R",
    )
    for extra in (
        "SUIT.shape.gii", "SUIT.C.scene", "SUIT.C.spec",
        "borders.txt", "fissures_flat.border",
    ):
        if (source / extra).exists():
            bin_.drop(f"SUITPy/{extra}", "non-mesh (overlay/scene/borders)")
    return bin_.result


def _pick_gifti(source: Path, stem: str) -> tuple[Path, list[Path]]:
    """Prefer ``<stem>.surf.gii`` over ``<stem>.gii`` (§6.4 one per mesh)."""
    surf = source / f"{stem}.surf.gii"
    plain = source / f"{stem}.gii"
    if surf.exists():
        return surf, ([plain] if plain.exists() else [])
    return plain, []


def stage_enigma(source: Path, dataset_root: Path) -> StageResult:
    """ENIGMA net-new subcortex (sctx).

    Only the standalone subcortical mesh is net-new. The ``fsa5_with_sctx``
    composite (fsa5 pial cortex, Δ=0 on its 10242-vertex cortical block, glued
    to the subcortex) and its sphere are dropped per the M3 maintainer
    decision — a redundant whole-brain plotting mesh, not a distinct surface.
    """
    bin_ = _Bin(dataset_root)
    for h in ("lh", "rh"):
        # subcortical surface — its own ENIGMA space, no standard density.
        src = source / f"sctx_{h}.gii"
        bin_.copy(
            src, f"tpl-ENIGMA_hemi-{HEMI[h]}_subcortex.surf.gii",
            source=f"ENIGMA/{src.name}", cls="N",
        )
        # fsa5 + subcortex composite mesh (+ its sphere): dropped (M3).
        keep, drops = _pick_gifti(source, f"fsa5_with_sctx_{h}")
        bin_.drop(
            f"ENIGMA/{keep.name}",
            "redundant fsa5-pial+subcortex plotting composite (M3 decision)",
        )
        for d in drops:
            bin_.drop(f"ENIGMA/{d.name}", "duplicate GIfTI format (§6.4)")
        sph = source / f"fsa5_with_sctx_sphere_{h}.gii"
        if sph.exists():
            bin_.drop(
                f"ENIGMA/{sph.name}",
                "sphere for dropped composite (M3 decision)",
            )
        for m in (f"fsa5_with_sctx_{h}_mask.csv",):
            if (source / m).exists():
                bin_.drop(f"ENIGMA/{m}", "non-mesh (vertex mask)")
    return bin_.result


def stage_fsaverage_enigma(source: Path, dataset_root: Path) -> StageResult:
    """ENIGMA fsaverage-family cortical surfaces.

    Per the M3 geometry audit: fsa (164k) and fsa5 (10k) — mesh **and**
    sphere — are byte-identical (Δ=0) to the shipped fsaverage white/pial and
    sphere, so they are dropped as pure redundancy. Only fsa6 (41k), which
    matches no shipped surface, survives — carried ``desc-enigma`` pial (its
    fold family, confirmed by rendering) with a flag noting the ~0.6× scale
    anomaly of the ENIGMA source geometry.
    """
    import nibabel as nib  # deferred; only the enigma pass needs it

    bin_ = _Bin(dataset_root)
    # Redundant families: mesh + sphere proven identical to a shipped surface.
    for stem, sphere_stem, twin in (
        ("fsa", "fsa_sphere", "white"),   # 164k == shipped white (Δ=0)
        ("fsa5", "fsa5_sphere", "pial"),  # 10k  == shipped pial  (Δ=0)
    ):
        for h in ("lh", "rh"):
            keep, drops = _pick_gifti(source, f"{stem}_{h}")
            bin_.drop(
                f"ENIGMA/{keep.name}",
                f"byte-identical to shipped fsaverage {twin} (Δ=0); "
                f"pure redundancy (M3 audit)",
            )
            for d in drops:
                bin_.drop(f"ENIGMA/{d.name}", "duplicate GIfTI format (§6.4)")
            sph = source / f"{sphere_stem}_{h}.gii"
            if sph.exists():
                bin_.drop(
                    f"ENIGMA/{sph.name}",
                    "byte-identical to shipped fsaverage sphere (Δ=0); "
                    "pure redundancy (M3 audit)",
                )
            mask = source / f"{stem}_{h}_mask.csv"
            if mask.exists():
                bin_.drop(f"ENIGMA/{mask.name}", "non-mesh (vertex mask)")

    # fsa6 (41k): pial-family fold structure (rendered), distinct ~0.6×-scale
    # brain — kept desc-enigma pial with the scale-anomaly flag.
    for h in ("lh", "rh"):
        keep, drops = _pick_gifti(source, f"fsa6_{h}")
        nv = _n_vertices(nib, keep)
        den = ENIGMA_DEN[nv]
        bin_.copy(
            keep,
            f"tpl-fsaverage_den-{den}_hemi-{HEMI[h]}_desc-enigma_"
            f"{ENIGMA_CORTICAL_SUFFIX}.surf.gii",
            source=f"ENIGMA/{keep.name}", cls="R", note=_SUFFIX_INFERRED,
        )
        for d in drops:
            bin_.drop(f"ENIGMA/{d.name}", "duplicate GIfTI format (§6.4)")
        mask = source / f"fsa6_{h}_mask.csv"
        if mask.exists():
            bin_.drop(f"ENIGMA/{mask.name}", "non-mesh (vertex mask)")
    return bin_.result


def stage_fslr_enigma(source: Path, dataset_root: Path) -> StageResult:
    """ENIGMA conte69-32k → fsLR-32k midthickness desc-enigma redundancy."""
    bin_ = _Bin(dataset_root)
    for h in ("lh", "rh"):
        src = source / f"conte69_32k_{h}.gii"
        bin_.copy(
            src,
            f"tpl-fsLR_den-32k_hemi-{HEMI[h]}_desc-enigma_"
            f"midthickness.surf.gii",
            source=f"ENIGMA/{src.name}", cls="R",
        )
        sph = source / f"conte69_32k_{h}_sphere.gii"
        if sph.exists():
            bin_.copy(
                sph,
                f"tpl-fsLR_den-32k_hemi-{HEMI[h]}_desc-enigma_"
                f"sphere.surf.gii",
                source=f"ENIGMA/{sph.name}", cls="R",
            )
        for m in (f"conte69_32k_{h}_mask.csv",
                  f"conte69_32k_{h}_temporal_mask.csv"):
            if (source / m).exists():
                bin_.drop(f"ENIGMA/{m}", "non-mesh (vertex mask)")
    return bin_.result


def stage_hippunfold(source: Path, dataset_root: Path) -> StageResult:
    """HippUnfold canonical hipp/dentate — already BIDS-named upstream."""
    bin_ = _Bin(dataset_root)
    keep = [
        "tpl-avg_space-canonical_den-0p5mm_label-hipp_midthickness.surf.gii",
        "tpl-avg_space-canonical_den-2mm_label-hipp_midthickness.surf.gii",
        "tpl-avg_space-canonical_den-2mm_label-dentate_midthickness.surf.gii",
    ]
    for name in keep:
        rel = name.replace("tpl-avg_", "tpl-hippunfold_", 1)
        bin_.copy(source / name, rel, source=f"ENIGMA/{name}", cls="N")
    orig = (
        "tpl-avg_space-canonical_den-2mm_label-hipp_"
        "midthickness_orig.surf.gii"
    )
    if (source / orig).exists():
        bin_.drop(f"ENIGMA/{orig}", "duplicate of den-2mm hipp (_orig)")
    return bin_.result


# hcp-utils S1200 MSMAll: (source basename, suffix, class)
_HCP_MESHES = [
    ("pial_MSMAll", "pial", "N"),
    ("white_MSMAll", "white", "N"),
    ("midthickness_MSMAll", "midthickness", "N"),  # N*: distinct lineage
    ("inflated_MSMAll", "inflated", "R"),
    ("very_inflated_MSMAll", "veryinflated", "R"),
    ("sphere", "sphere", "R"),
    ("flat", "flat", "N"),  # templateflow fsLR-32k ships no flat
]


def stage_fslr_hcp(source: Path, dataset_root: Path) -> StageResult:
    """hcp-utils fsLR-32k MSMAll deltas → tpl-fsLR desc-MSMAll."""
    bin_ = _Bin(dataset_root)
    for h in ("L", "R"):
        for stem, suffix, cls in _HCP_MESHES:
            src = source / f"S1200.{h}.{stem}.32k_fs_LR.surf.gii"
            rel = f"tpl-fsLR_den-32k_hemi-{h}_desc-MSMAll_{suffix}.surf.gii"
            bin_.copy(src, rel, source=f"hcp-utils/{src.name}", cls=cls)
    for extra in sorted(source.glob("*.dscalar.nii")):
        bin_.drop(f"hcp-utils/{extra.name}", "non-mesh (dscalar overlay)")
    return bin_.result


# --------------------------------------------------------------------------- #
# Small nibabel shim                                                          #
# --------------------------------------------------------------------------- #

def _n_vertices(nib, path: Path) -> int:
    g = nib.load(str(path))
    for d in g.darrays:
        if int(d.intent) == 1008:  # NIFTI_INTENT_POINTSET
            return int(d.dims[0])
    return int(g.darrays[0].dims[0])


# --------------------------------------------------------------------------- #
# Pass registry: (dataset, pass_name) -> stager                              #
# --------------------------------------------------------------------------- #

STAGERS: dict[tuple[str, str], Callable[[Path, Path], StageResult]] = {
    ("annotations", "neuromaps-osf"): stage_annotations_osf,
    ("annotations", "hypercoil"): stage_annotations_hypercoil,
    ("tpl-civet", "neuromaps-osf"): stage_civet,
    ("tpl-fsaverage", "neuromaps-osf"): stage_fsaverage_osf,
    ("tpl-fsaverage", "enigma"): stage_fsaverage_enigma,
    ("tpl-fsLR", "neuromaps-osf"): stage_fslr_osf,
    ("tpl-fsLR", "hcp"): stage_fslr_hcp,
    ("tpl-fsLR", "enigma"): stage_fslr_enigma,
    ("tpl-MNI152", "neuromaps-osf"): stage_mni152_osf,
    ("xfm-regfusion", "neuromaps-osf"): stage_regfusion,
    ("tpl-SUIT", "suitpy"): stage_suit,
    ("tpl-ENIGMA", "enigma"): stage_enigma,
    ("tpl-hippunfold", "enigma"): stage_hippunfold,
}


@dataclass
class DatasetSpec:
    """Per-dataset staging metadata (descriptor lineage + gate)."""

    kind: str              # "template" | "annotation" | "transform"
    provenance: str        # provenance/<name>.json for the descriptor
    requires_acceptance: bool
    default_pass: str      # single-pass default for the CLI
    # When gated but the deposit's own provenance is permissive, the
    # DataUseTerms are inherited from this acceptance-source template.
    acceptance_provenance: Optional[str] = None


# The nine M2 deposits (MIGRATION_IMPLEMENTATION.md §4.1). RequiresAcceptance
# is a *dataset* property: true iff the deposit carries any HCP-lineage bytes.
# tpl-fsLR bundles the HCP MSMAll deltas, so the whole deposit is gated even
# though its neuromaps/ENIGMA redundancy copies are permissive; it inherits
# the acceptance terms from the hcp template (its own neuromaps-osf provenance
# is permissive).
DATASETS: dict[str, DatasetSpec] = {
    "annotations": DatasetSpec("annotation", "neuromaps-osf", False,
                               "neuromaps-osf"),
    "tpl-civet": DatasetSpec("template", "civet", False, "neuromaps-osf"),
    "tpl-fsaverage": DatasetSpec("template", "neuromaps-osf", False,
                                 "neuromaps-osf"),
    "tpl-fsLR": DatasetSpec("template", "neuromaps-osf", True,
                            "neuromaps-osf", acceptance_provenance="hcp"),
    "tpl-MNI152": DatasetSpec("template", "neuromaps-osf", False,
                              "neuromaps-osf"),
    "xfm-regfusion": DatasetSpec("transform", "regfusion", False,
                                 "neuromaps-osf"),
    "tpl-SUIT": DatasetSpec("template", "suitpy", False, "suitpy"),
    "tpl-ENIGMA": DatasetSpec("template", "enigma", False, "enigma"),
    "tpl-hippunfold": DatasetSpec("template", "hippunfold", False, "enigma"),
}


def get_stager(
    dataset: str, pass_name: str
) -> Optional[Callable[[Path, Path], StageResult]]:
    return STAGERS.get((dataset, pass_name))

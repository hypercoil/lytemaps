# -*- coding: utf-8 -*-
"""Phase C.0 — nitransforms adapter smoke tests.

The adapter helpers in :mod:`lytemaps.resampling._nitransforms`
are internal scaffolding for vol2surf / surf2surf kernels that
land in Phases C.1 and C.3. These tests pin the contract:

- :func:`_to_surface_mesh` accepts (vertices, faces) tuples,
  GiftiImage objects, and pass-through SurfaceMesh.
- :func:`_vol2surf_via_nt` returns exact values at integer
  voxel positions (nearest + linear modes).
- :func:`_surf2surf_via_nt` identity-resample preserves the
  metric within barycentric numerical tolerance.

Tests use small synthetic inputs only — no network dependency.
"""
from __future__ import annotations

import nibabel as nib
import numpy as np
import pytest

from lytemaps.resampling._nitransforms import (
    _surf2surf_via_nt,
    _to_surface_mesh,
    _vol2surf_via_nt,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _ramp_volume(shape=(5, 5, 5)) -> nib.Nifti1Image:
    """A volume whose voxel value equals ``x + 10*y + 100*z``."""
    nx, ny, nz = shape
    arr = np.zeros(shape, dtype=np.float32)
    for x in range(nx):
        for y in range(ny):
            for z in range(nz):
                arr[x, y, z] = x + 10 * y + 100 * z
    return nib.Nifti1Image(arr, affine=np.eye(4))


def _flat_surface() -> tuple[np.ndarray, np.ndarray]:
    """Three vertices at known integer voxel positions."""
    vertices = np.array(
        [[1, 1, 1], [2, 3, 4], [0, 0, 0]], dtype=np.float32,
    )
    faces = np.array([[0, 1, 2]], dtype=np.int32)
    return vertices, faces


def _icosphere_gii():
    """Build a tiny GIfTI sphere for surface-resample tests."""
    # Templateflow-shaped (verts, faces); we just need the
    # coercion to work, not the math to converge.
    verts = np.array([
        [1, 0, 0], [-1, 0, 0],
        [0, 1, 0], [0, -1, 0],
        [0, 0, 1], [0, 0, -1],
    ], dtype=np.float32)
    faces = np.array([
        [0, 2, 4], [2, 1, 4], [1, 3, 4], [3, 0, 4],
        [2, 0, 5], [1, 2, 5], [3, 1, 5], [0, 3, 5],
    ], dtype=np.int32)
    g = nib.gifti.GiftiImage()
    g.add_gifti_data_array(nib.gifti.GiftiDataArray(
        data=verts,
        intent=nib.nifti1.intent_codes["NIFTI_INTENT_POINTSET"],
    ))
    g.add_gifti_data_array(nib.gifti.GiftiDataArray(
        data=faces,
        intent=nib.nifti1.intent_codes["NIFTI_INTENT_TRIANGLE"],
    ))
    return g, verts, faces


# ---------------------------------------------------------------------------
# _to_surface_mesh
# ---------------------------------------------------------------------------


class TestToSurfaceMesh:
    def test_accepts_array_pair(self):
        vertices, faces = _flat_surface()
        mesh = _to_surface_mesh((vertices, faces))
        assert mesh.npoints == 3

    def test_accepts_gifti_image(self):
        g, _, _ = _icosphere_gii()
        mesh = _to_surface_mesh(g)
        assert mesh.npoints == 6

    def test_pass_through_surface_mesh(self):
        from nitransforms.surface import SurfaceMesh

        vertices, faces = _flat_surface()
        original = SurfaceMesh.from_arrays(vertices, faces)
        passed = _to_surface_mesh(original)
        assert passed is original

    def test_rejects_unknown_type(self):
        with pytest.raises(TypeError, match="Expected"):
            _to_surface_mesh([1, 2, 3])  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# _vol2surf_via_nt
# ---------------------------------------------------------------------------


class TestVol2SurfViaNT:
    def test_nearest_returns_exact_voxel_values(self):
        vol = _ramp_volume()
        vertices, faces = _flat_surface()
        out = _vol2surf_via_nt(vol, vertices, faces, method="nearest")
        # The ramp encodes x + 10*y + 100*z; vertices at (1,1,1),
        # (2,3,4), (0,0,0) → 111, 432, 0.
        np.testing.assert_allclose(out, [111, 432, 0])

    def test_linear_matches_nearest_at_integer_positions(self):
        # Linear interp at integer voxel centres == nearest.
        vol = _ramp_volume()
        vertices, faces = _flat_surface()
        out = _vol2surf_via_nt(vol, vertices, faces, method="linear")
        np.testing.assert_allclose(out, [111, 432, 0])

    def test_linear_interpolates_between_voxels(self):
        # Vertices at half-voxel positions should linearly
        # interpolate. (0.5, 0, 0) between (0,0,0)=0 and
        # (1,0,0)=1 → 0.5; (1.5, 1, 1) between 111 and 112 →
        # 111.5.
        vol = _ramp_volume()
        vertices = np.array(
            [[0.5, 0, 0], [1.5, 1, 1]], dtype=np.float32,
        )
        faces = np.array([[0, 1, 0]], dtype=np.int32)
        out = _vol2surf_via_nt(vol, vertices, faces, method="linear")
        np.testing.assert_allclose(out, [0.5, 111.5], atol=1e-5)

    def test_output_is_ndarray(self):
        vol = _ramp_volume()
        vertices, faces = _flat_surface()
        out = _vol2surf_via_nt(vol, vertices, faces)
        assert isinstance(out, np.ndarray)


# ---------------------------------------------------------------------------
# _surf2surf_via_nt
# ---------------------------------------------------------------------------


class TestSurf2SurfViaNT:
    def test_identity_resample_preserves_metric_2d_batch(self):
        # SurfaceResampler requires bigger surfaces to build
        # neighbour LUTs without KeyError. Use a real fsLR
        # sphere via lytemaps fetch (cached on disk after the
        # network probe run); skip if unavailable.
        pytest.importorskip("nitransforms")
        try:
            from lytemaps.datasets import fetch_surface

            paths = fetch_surface(
                template="fsLR", hemi="L",
                suffix="sphere", density="32k",
                verbose=0,
            )
        except Exception:
            pytest.skip("fsLR sphere not available locally")

        if isinstance(paths, list):
            path = next(
                p for p in paths if "space-fsaverage" not in str(p)
            )
        else:
            path = paths
        g = nib.load(str(path))
        verts = g.darrays[0].data
        faces = g.darrays[1].data
        rng = np.random.default_rng(0)
        # 2-D (T, N) batch.
        metric = rng.standard_normal((3, verts.shape[0]))
        out = _surf2surf_via_nt(
            metric, (verts, faces), (verts, faces),
        )
        assert out.shape == metric.shape
        # Barycentric identity resample isn't bit-exact; it's
        # numerically close.
        np.testing.assert_allclose(out, metric, atol=1e-3)

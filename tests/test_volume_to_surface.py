# -*- coding: utf-8 -*-
"""Phase C.1 — vol2surf public API tests.

The kernel (:func:`_vol2surf_via_nt`) is already covered by
``test_resampling_nt_adapter.py``. This file exercises the
public surface — argument validation, frame-mismatch guard,
path coercion, return shape semantics — that lands in
:func:`sample_volume_onto_surface`.
"""
from __future__ import annotations

import nibabel as nib
import numpy as np
import pytest

from lytemaps.resampling import sample_volume_onto_surface


def _ramp_volume(shape=(5, 5, 5)) -> nib.Nifti1Image:
    """Volume whose voxel value equals x + 10*y + 100*z."""
    nx, ny, nz = shape
    arr = np.zeros(shape, dtype=np.float32)
    for x in range(nx):
        for y in range(ny):
            for z in range(nz):
                arr[x, y, z] = x + 10 * y + 100 * z
    return nib.Nifti1Image(arr, affine=np.eye(4))


def _verts_faces():
    vertices = np.array(
        [[1, 1, 1], [2, 3, 4], [0, 0, 0]], dtype=np.float32,
    )
    faces = np.array([[0, 1, 2]], dtype=np.int32)
    return vertices, faces


class TestSampleVolumeOntoSurface:
    def test_acceptance_known_voxel_values(self):
        # Acceptance criterion for C.1 per the implementation
        # plan: synthetic NIfTI sampled at integer voxel centres
        # returns the same values.
        vol = _ramp_volume()
        v, f = _verts_faces()
        out = sample_volume_onto_surface(vol, v, f, method="nearest")
        np.testing.assert_allclose(out, [111, 432, 0])

    def test_linear_default(self):
        vol = _ramp_volume()
        v, f = _verts_faces()
        out = sample_volume_onto_surface(vol, v, f)  # method='linear'
        # Vertices on integer centres → linear == nearest.
        np.testing.assert_allclose(out, [111, 432, 0])

    def test_linear_interpolates_between_voxels(self):
        vol = _ramp_volume()
        v = np.array(
            [[0.5, 0, 0], [1.5, 1, 1]], dtype=np.float32,
        )
        f = np.array([[0, 1, 0]], dtype=np.int32)
        out = sample_volume_onto_surface(vol, v, f, method="linear")
        # (0.5, 0, 0): midway between voxel 0=0 and voxel 1=1 → 0.5
        # (1.5, 1, 1): midway between voxel 111 and 112 → 111.5
        np.testing.assert_allclose(out, [0.5, 111.5], atol=1e-5)

    def test_accepts_path(self, tmp_path):
        vol = _ramp_volume()
        path = tmp_path / "ramp.nii.gz"
        nib.save(vol, str(path))
        v, f = _verts_faces()
        out = sample_volume_onto_surface(path, v, f, method="nearest")
        np.testing.assert_allclose(out, [111, 432, 0])

    def test_accepts_string_path(self, tmp_path):
        vol = _ramp_volume()
        path = tmp_path / "ramp.nii.gz"
        nib.save(vol, str(path))
        v, f = _verts_faces()
        out = sample_volume_onto_surface(str(path), v, f, method="nearest")
        np.testing.assert_allclose(out, [111, 432, 0])

    def test_rejects_invalid_method(self):
        vol = _ramp_volume()
        v, f = _verts_faces()
        with pytest.raises(ValueError, match="method"):
            sample_volume_onto_surface(vol, v, f, method="cubic")

    def test_rejects_wrong_volume_type(self):
        v, f = _verts_faces()
        with pytest.raises(TypeError, match="Nifti1Image"):
            sample_volume_onto_surface(42, v, f)  # type: ignore[arg-type]

    def test_rejects_bad_vertex_shape(self):
        vol = _ramp_volume()
        v = np.array([1, 2, 3], dtype=np.float32)  # (3,) not (N, 3)
        f = np.array([[0, 1, 2]], dtype=np.int32)
        with pytest.raises(ValueError, match="vertices"):
            sample_volume_onto_surface(vol, v, f)

    def test_rejects_bad_face_shape(self):
        vol = _ramp_volume()
        v = np.zeros((3, 3), dtype=np.float32)
        f = np.array([[0, 1]], dtype=np.int32)  # (M, 2) not (M, 3)
        with pytest.raises(ValueError, match="faces"):
            sample_volume_onto_surface(vol, v, f)

    def test_matching_frames_no_error(self):
        # Both frames provided + identical → identity sample.
        vol = _ramp_volume()
        v, f = _verts_faces()
        out = sample_volume_onto_surface(
            vol, v, f, method="nearest",
            volume_frame="RAS", surface_frame="RAS",
        )
        np.testing.assert_allclose(out, [111, 432, 0])

    def test_frame_mismatch_raises_not_implemented(self):
        # 'scanner' is not in the RAS-like alias set, so 'MNI'
        # vs 'scanner' is a genuinely incompatible pair.
        vol = _ramp_volume()
        v, f = _verts_faces()
        with pytest.raises(NotImplementedError, match="Cross-frame"):
            sample_volume_onto_surface(
                vol, v, f,
                volume_frame="MNI", surface_frame="scanner",
            )

    def test_frame_none_defaults_to_identity(self):
        # The 95% case: callers don't pass frames; identity
        # sample proceeds with no fuss.
        vol = _ramp_volume()
        v, f = _verts_faces()
        out = sample_volume_onto_surface(
            vol, v, f, method="nearest",
        )
        np.testing.assert_allclose(out, [111, 432, 0])

    def test_returns_ndarray(self):
        vol = _ramp_volume()
        v, f = _verts_faces()
        out = sample_volume_onto_surface(vol, v, f)
        assert isinstance(out, np.ndarray)


# ---------------------------------------------------------------------------
# C.2 — masking, 4-D, fill_value, frame inference
# ---------------------------------------------------------------------------


def _ramp_4d(shape=(5, 5, 5), n_t: int = 3) -> nib.Nifti1Image:
    """4-D ramp: arr[x,y,z,t] = x + 10*y + 100*z + 1000*t."""
    nx, ny, nz = shape
    arr = np.zeros((nx, ny, nz, n_t), dtype=np.float32)
    for t in range(n_t):
        for x in range(nx):
            for y in range(ny):
                for z in range(nz):
                    arr[x, y, z, t] = x + 10 * y + 100 * z + 1000 * t
    return nib.Nifti1Image(arr, affine=np.eye(4))


class TestFourDimensional:
    def test_4d_returns_t_by_n(self):
        vol = _ramp_4d(n_t=3)
        v, f = _verts_faces()
        out = sample_volume_onto_surface(vol, v, f, method="nearest")
        # (T, N) = (3, 3): vertex (1,1,1)=111, (2,3,4)=432, (0,0,0)=0
        # at each timepoint t in {0,1,2} with +1000*t offset.
        expected = np.array([
            [111, 432, 0],
            [1111, 1432, 1000],
            [2111, 2432, 2000],
        ], dtype=np.float32)
        np.testing.assert_allclose(out, expected)

    def test_4d_single_timepoint(self):
        # 4-D with size-1 time axis still gets the (1, N) shape.
        vol = _ramp_4d(n_t=1)
        v, f = _verts_faces()
        out = sample_volume_onto_surface(vol, v, f, method="nearest")
        assert out.shape == (1, 3)


class TestFillValue:
    def test_oob_vertex_returns_fill_value(self):
        # Volume bounds are 0..4; vertex at 100 is OOB.
        vol = _ramp_volume()
        v = np.array(
            [[100, 100, 100], [1, 1, 1]], dtype=np.float32,
        )
        f = np.array([[0, 1, 0]], dtype=np.int32)
        out = sample_volume_onto_surface(
            vol, v, f, method="nearest", fill_value=999.0,
        )
        np.testing.assert_allclose(out, [999.0, 111.0])

    def test_default_fill_is_zero(self):
        vol = _ramp_volume()
        v = np.array([[100, 100, 100]], dtype=np.float32)
        # _sanity_check_frames will warn for this case; ignore.
        f = np.array([[0, 0, 0]], dtype=np.int32)
        v2 = np.array(
            [[100, 100, 100], [0, 0, 0]], dtype=np.float32,
        )
        f2 = np.array([[0, 1, 0]], dtype=np.int32)
        out = sample_volume_onto_surface(vol, v2, f2, method="nearest")
        # First vertex OOB → 0 (default fill).
        assert out[0] == 0.0


class TestMaskAndThreshold:
    def test_mask_zeroes_voxels(self):
        vol = _ramp_volume()
        v, f = _verts_faces()
        # Mask: keep only voxels at z >= 2. Vertex (1,1,1) has
        # z=1 → masked out → 0. Vertex (2,3,4) has z=4 → kept.
        mask = np.zeros((5, 5, 5), dtype=bool)
        mask[:, :, 2:] = True
        out = sample_volume_onto_surface(
            vol, v, f, method="nearest", mask=mask,
        )
        np.testing.assert_allclose(out, [0, 432, 0])

    def test_threshold_zeroes_subthreshold_voxels(self):
        vol = _ramp_volume()
        v, f = _verts_faces()
        # threshold=200 → voxels with |v| <= 200 zeroed.
        # (1,1,1)=111 ≤ 200 → zeroed; (2,3,4)=432 > 200 → kept;
        # (0,0,0)=0 ≤ 200 → zeroed (was already 0).
        out = sample_volume_onto_surface(
            vol, v, f, method="nearest", threshold=200.0,
        )
        np.testing.assert_allclose(out, [0, 432, 0])

    def test_mask_wrong_shape_raises(self):
        vol = _ramp_volume()
        v, f = _verts_faces()
        with pytest.raises(ValueError, match="mask shape"):
            sample_volume_onto_surface(
                vol, v, f, mask=np.zeros((3, 3, 3), dtype=bool),
            )

    def test_mask_wins_over_threshold(self):
        # When both are provided, mask wins; threshold ignored.
        vol = _ramp_volume()
        v, f = _verts_faces()
        # Mask zeros nothing; threshold would zero (1,1,1) etc.
        # We should see the un-thresholded values.
        mask = np.ones((5, 5, 5), dtype=bool)
        out = sample_volume_onto_surface(
            vol, v, f, method="nearest",
            mask=mask, threshold=999.0,
        )
        np.testing.assert_allclose(out, [111, 432, 0])


class TestFrameInferenceAndAliasing:
    def test_volume_frame_inferred_from_sform_mni(self):
        # Build a volume with sform_code=4 (NIFTI_XFORM_MNI_152).
        arr = np.zeros((3, 3, 3), dtype=np.float32)
        img = nib.Nifti1Image(arr, affine=np.eye(4))
        img.header.set_sform(np.eye(4), code=4)
        v, f = _verts_faces()
        # surface_frame='MNI' matches inferred volume_frame='MNI';
        # no error.
        out = sample_volume_onto_surface(
            img, v, f, method="nearest", surface_frame="MNI",
        )
        assert out.shape == (3,)

    def test_volume_frame_inferred_from_qform_fallback(self):
        # sform unset (code 0), qform set to 1 (scanner).
        arr = np.zeros((3, 3, 3), dtype=np.float32)
        img = nib.Nifti1Image(arr, affine=np.eye(4))
        img.header.set_sform(np.eye(4), code=0)
        img.header.set_qform(np.eye(4), code=1)
        from lytemaps.resampling.volume_to_surface import (
            _infer_volume_frame,
        )
        assert _infer_volume_frame(img) == "scanner"

    def test_frame_inferred_then_mismatch_raises(self):
        arr = np.zeros((3, 3, 3), dtype=np.float32)
        img = nib.Nifti1Image(arr, affine=np.eye(4))
        # Volume tagged scanner; surface tagged MNI — incompatible.
        img.header.set_sform(np.eye(4), code=1)
        v, f = _verts_faces()
        with pytest.raises(NotImplementedError, match="Cross-frame"):
            sample_volume_onto_surface(
                img, v, f, surface_frame="MNI",
            )

    def test_ras_mni_aliasing(self):
        # 'RAS' and 'MNI' are compatible (same axis convention,
        # mm units). No error even though labels differ.
        vol = _ramp_volume()
        v, f = _verts_faces()
        out = sample_volume_onto_surface(
            vol, v, f, method="nearest",
            volume_frame="RAS", surface_frame="MNI",
        )
        np.testing.assert_allclose(out, [111, 432, 0])

    def test_check_frames_bypass(self):
        # check_frames=False silences the guard even when labels
        # disagree.
        vol = _ramp_volume()
        v, f = _verts_faces()
        out = sample_volume_onto_surface(
            vol, v, f, method="nearest",
            volume_frame="MNI", surface_frame="scanner",
            check_frames=False,
        )
        np.testing.assert_allclose(out, [111, 432, 0])


class TestSanityCheckFrames:
    def test_sane_centroid_no_warning(self):
        vol = _ramp_volume()
        v, f = _verts_faces()  # centroid is (1, 1.33, 1.67) — well inside
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            sample_volume_onto_surface(vol, v, f, method="nearest")

    def test_far_centroid_warns(self):
        # Centroid (1000, 1000, 1000) is miles outside the
        # 5x5x5 volume — should warn.
        vol = _ramp_volume()
        v = np.array(
            [[1000, 1000, 1000], [1001, 1001, 1001]], dtype=np.float32,
        )
        f = np.array([[0, 1, 0]], dtype=np.int32)
        with pytest.warns(UserWarning, match="centroid"):
            sample_volume_onto_surface(vol, v, f, method="nearest")

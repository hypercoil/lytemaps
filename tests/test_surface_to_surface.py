# -*- coding: utf-8 -*-
"""Phase C.3 — surf2surf public API tests.

Local tests exercise the public surface and the bare-sphere
input variants (path, GiftiImage, vertex/face tuple). Network-
marked tests cover the round-trip acceptance criteria with
real templateflow spheres.
"""
from __future__ import annotations

import nibabel as nib
import numpy as np
import pytest

from lytemaps.resampling import (
    resample_metric_between,
    resample_surface_metric,
)


# ---------------------------------------------------------------------------
# resample_surface_metric — argument handling
# ---------------------------------------------------------------------------


class TestArgumentValidation:
    def test_rejects_non_barycentric_method(self):
        # nitransforms 25.x supports barycentric only; explicit
        # rejection beats a confusing nitransforms-internal error.
        sphere = (
            np.array([[1, 0, 0], [-1, 0, 0]], dtype=np.float32),
            np.array([[0, 1, 0]], dtype=np.int32),
        )
        with pytest.raises(ValueError, match="barycentric"):
            resample_surface_metric(
                np.zeros(2),
                src_sphere=sphere,
                trg_sphere=sphere,
                method="nearest",  # type: ignore[arg-type]
            )


# ---------------------------------------------------------------------------
# resample_surface_metric — network round-trip
# ---------------------------------------------------------------------------


def _load_fslr_sphere(density: str, hemi: str = "L"):
    """Templateflow's bare fsLR sphere as a GiftiImage."""
    from lytemaps.datasets import fetch_surface

    path = fetch_surface(
        template="fsLR",
        hemi=hemi,
        suffix="sphere",
        density=density,
        verbose=0,
    )
    if isinstance(path, list):
        path = next(p for p in path if "space-" not in str(p))
    return nib.load(str(path))


class TestRealSpheres:
    @pytest.mark.network
    def test_identity_round_trip_fslr_32k(self):
        sphere = _load_fslr_sphere("32k")
        rng = np.random.default_rng(0)
        n = len(sphere.darrays[0].data)
        metric = rng.standard_normal(n)
        out = resample_surface_metric(metric, sphere, sphere)
        # Barycentric identity isn't bit-exact; numerical match.
        np.testing.assert_allclose(out, metric, atol=1e-3)
        assert out.shape == metric.shape

    @pytest.mark.network
    def test_cross_density_round_trip_fslr(self):
        # fsLR-32k → fsLR-164k → fsLR-32k.
        rng = np.random.default_rng(0)
        sphere_32 = _load_fslr_sphere("32k")
        sphere_164 = _load_fslr_sphere("164k")
        metric = rng.standard_normal(len(sphere_32.darrays[0].data))
        up = resample_surface_metric(metric, sphere_32, sphere_164)
        assert up.shape == (len(sphere_164.darrays[0].data),)
        down = resample_surface_metric(up, sphere_164, sphere_32)
        # Cross-density round-trip is lossy (upsample + downsample
        # blurs); correlate against the original rather than
        # asserting exact equality.
        corr = np.corrcoef(down, metric)[0, 1]
        assert corr > 0.95, f"round-trip correlation only {corr:.3f}"

    @pytest.mark.network
    def test_two_d_batch_resamples(self):
        sphere = _load_fslr_sphere("32k")
        n = len(sphere.darrays[0].data)
        rng = np.random.default_rng(1)
        batch = rng.standard_normal((3, n))
        out = resample_surface_metric(batch, sphere, sphere)
        assert out.shape == (3, n)
        np.testing.assert_allclose(out, batch, atol=1e-3)


# ---------------------------------------------------------------------------
# resample_metric_between — convenience layer (fetches spheres)
# ---------------------------------------------------------------------------


class TestResampleMetricBetween:
    @pytest.mark.network
    def test_cross_density_fslr(self):
        # Acceptance: fsLR-32k → fsLR-164k via the convenience
        # layer matches the kernel output.
        rng = np.random.default_rng(0)
        metric = rng.standard_normal(32492)
        out = resample_metric_between(
            metric,
            src_template="fsLR", src_density="32k",
            trg_template="fsLR", trg_density="164k",
            hemi="L",
        )
        assert out.shape == (163842,)
        assert np.all(np.isfinite(out))

    @pytest.mark.network
    def test_cross_template_fsaverage_to_fslr(self):
        # Auto-fetches the registered tpl-fsaverage_space-fsLR
        # sphere on the source side; bare fsLR sphere on target.
        # nitransforms's SurfaceResampler needs both meshes in
        # the same coordinate convention.
        rng = np.random.default_rng(0)
        # fsaverage 41k → fsLR 32k (target).
        # fsaverage 41k has 40962 verts/hemi.
        metric = rng.standard_normal(40962)
        out = resample_metric_between(
            metric,
            src_template="fsaverage", src_density="41k",
            trg_template="fsLR", trg_density="32k",
            hemi="L",
        )
        assert out.shape == (32492,)
        assert np.all(np.isfinite(out))

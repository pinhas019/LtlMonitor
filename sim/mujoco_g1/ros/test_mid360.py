"""The sim MID-360 driver (ros/mid360.py): what it makes of the plugin's raw rays."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mid360 as L  # noqa: E402


def test_no_returns_dropped_range_noise_along_the_ray_and_intensity():
    raw = np.array([[2.0, 0.0, 0.0], [np.nan] * 3, [0.0, 3.0, 4.0], [0.0, 0.0, 0.0]])
    out = L.driver_points(raw, np.random.default_rng(0), noise=0.05)
    assert out.shape == (2, 4) and out.dtype == np.float32
    assert np.all(out[:, 3] == L.INTENSITY)
    unit = out[:, :3] / np.linalg.norm(out[:, :3], axis=1)[:, None]
    assert np.allclose(unit, [[1, 0, 0], [0, 0.6, 0.8]], atol=1e-6)        # direction kept
    assert np.all(np.abs(np.linalg.norm(out[:, :3], axis=1) - [2.0, 5.0]) < 0.3)


def test_no_scans_without_fresh_odometry():
    assert not L.fresh(10.0, None)
    assert L.fresh(10.0, 9.9) and not L.fresh(10.0, 9.7)

"""ros/t265_odom.DriftOdom: the T265 stand-in's drift model."""
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "ros"))
from t265_odom import DriftOdom  # noqa: E402


def walk(d, n=1000, step=0.01):
    out = None
    for i in range(n + 1):
        out = d.step(i * step, 0.0, 0.0, 0.01)
    return out


def test_no_error_is_the_truth():
    x, y, yaw = walk(DriftOdom(0.0, 0.0, 0.0))
    assert abs(x - 10.0) < 1e-9 and abs(y) < 1e-9 and yaw == 0.0


def test_scale_error_grows_with_distance():
    x, _, _ = walk(DriftOdom(0.01, 0.0, 0.0))
    assert abs(x - 10.1) < 1e-9


def test_heading_drift_bends_the_path_and_shows_in_yaw():
    d = DriftOdom(0.0, 0.05, 0.0, random.Random(1))
    x, y, yaw = walk(d)
    assert abs(yaw - d.yaw_err) < 1e-12 and yaw != 0.0
    assert abs(math.hypot(x, y) - 10.0) < 0.05 and abs(y) > 1e-3

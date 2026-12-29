"""Rotations as (w, x, y, z). Pure Python."""
import math
from typing import NamedTuple


class Mount(NamedTuple):
    """Where a sensor goes: a prim to parent it to and its pose there (x forward, z up)."""
    parent: str
    pos: tuple
    quat: tuple


def quat_mul(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (aw * bw - ax * bx - ay * by - az * bz,
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw)


def quat_from_rpy(rpy_deg):
    """Fixed-axis roll, pitch, yaw (URDF): Rz @ Ry @ Rx."""
    (cr, sr), (cp, sp), (cy, sy) = ((math.cos(math.radians(a) / 2), math.sin(math.radians(a) / 2))
                                    for a in rpy_deg)
    return quat_mul((cy, 0, 0, sy), quat_mul((cp, 0, sp, 0), (cr, sr, 0, 0)))


# A USD camera looks along -Z with +Y up; mounts are x forward, z up.
MOUNT_TO_USD_CAMERA = (0.5, 0.5, -0.5, -0.5)


def linspace(lo, hi, n):
    return [lo + (hi - lo) * i / (n - 1) for i in range(n)] if n > 1 else [(lo + hi) / 2]

"""The sim MID-360 against the maze: floor and a wall where they are, in the pc's frame."""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
mujoco = pytest.importorskip("mujoco")
import mid360 as L  # noqa: E402

XML = "/opt/g1/maze.xml"


@pytest.mark.skipif(not os.path.exists(XML), reason="the maze is built into the image")
def test_hits_land_on_the_floor_and_the_south_wall_in_the_pc_convention():
    m = mujoco.MjModel.from_xml_path(XML)
    d = mujoco.MjData(m)
    mujoco.mj_resetDataKeyframe(m, d, m.key("stand").id)
    lidar = L.Mid360(m, points=20000, noise=0.0, seed=1)
    xyz = lidar.scan(d.qpos.copy())
    origin, r_ws = lidar.pose(d.qpos.copy())
    world = xyz @ r_ws.T + origin
    assert world[:, 2].min() > -1e-3                                  # nothing below the floor
    floor = world[np.abs(world[:, 2]) < 1e-3]
    assert len(floor) > 2000
    south = world[(np.abs(world[:, 0]) < 0.5) & (world[:, 1] < -0.5) & (world[:, 2] > 0.1) & (world[:, 2] < 0.9)]
    assert len(south) > 20 and np.allclose(south[:, 1], -0.95, atol=1e-3)   # the wall face
    # the pc reads robot = R(180, 2.3, 0) . sensor (its lidar_* defaults): upside-down, so
    # the sensor's +52 deg reaches the floor: most hits below the horizon, floor ~ -height
    robot = xyz @ L.rotation(*L.MOUNT_RPY_DEG).T
    assert (robot[:, 2] < 0).mean() > 0.7
    fz = robot[np.abs(world[:, 2]) < 1e-3][:, 2]
    assert abs(np.median(fz) + origin[2]) < 0.1, (np.median(fz), origin[2])
    assert 1.0 < origin[2] < 1.4                                     # head height

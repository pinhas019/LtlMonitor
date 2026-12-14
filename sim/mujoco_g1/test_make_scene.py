"""make_scene's camera mount against the config's nominal matrix (pick_place.yaml)."""
import math

from make_scene import optical_xyaxes


def test_pure_pitch_matches_the_configs_nominal_matrix():
    # nominal T_pelvis_optical columns: optical x = (0,-1,0), optical y = (-0.7385,0,-0.6743)
    x, y = optical_xyaxes((0.0, 47.6, 0.0))[:3], optical_xyaxes((0.0, 47.6, 0.0))[3:]
    assert all(abs(a - b) < 1e-4 for a, b in zip(x, (0.0, -1.0, 0.0)))
    assert all(abs(a - b) < 1e-4 for a, b in zip(y, (0.7385, 0.0, 0.6743)))  # -optical y


def test_axes_stay_orthonormal_with_roll_and_yaw():
    v = optical_xyaxes((-0.11, 47.54, 1.46))
    x, y = v[:3], v[3:]
    assert abs(sum(a * a for a in x) - 1) < 1e-9 and abs(sum(a * a for a in y) - 1) < 1e-9
    assert abs(sum(a * b for a, b in zip(x, y))) < 1e-9


def test_every_hinge_has_rotor_armature():
    """A wrist without armature buzzes under the upper-body PD (2026-12-13)."""
    import os
    import mujoco
    import pytest
    if not os.path.exists("/opt/g1/maze.xml"):
        pytest.skip("the scene is built into the image")
    m = mujoco.MjModel.from_xml_path("/opt/g1/maze.xml")
    hinges = [j for j in range(m.njnt) if m.jnt_type[j] == mujoco.mjtJoint.mjJNT_HINGE]
    assert hinges and all(m.dof_armature[m.jnt_dofadr[j]] >= 0.01 for j in hinges)


def test_the_mid360_site_is_the_pcs_mount_and_the_sim_loads_the_plugin():
    """The lidar plugin's frame = the pc's lidar_* mount: robot = R(180, 2.3, 0) . sensor."""
    import os
    import mujoco
    import numpy as np
    import pytest
    if not os.path.exists("/opt/g1/maze.xml"):
        pytest.skip("the scene is built into the image")
    m = mujoco.MjModel.from_xml_path("/opt/g1/maze.xml")
    s = m.site("mid360")
    assert m.body(m.site_bodyid[s.id]).name == "torso_link"
    assert np.allclose(m.site_pos[s.id], (0.0003, 0.0, 0.416))
    r = np.zeros(9)
    mujoco.mju_quat2Mat(r, m.site_quat[s.id])
    c, sn = math.cos(math.radians(2.3)), math.sin(math.radians(2.3))
    want = np.array([[c, 0, sn], [0, 1, 0], [-sn, 0, c]]) @ np.diag([1.0, -1.0, -1.0])  # Ry(2.3) Rx(180)
    assert np.allclose(r.reshape(3, 3), want, atol=1e-9)
    sim = open("/opt/g1/maze_sim.xml", encoding="utf-8").read()
    assert '<include file="maze.xml"/>' in sim and 'plugin="mujoco.plugin.lidar"' in sim
    assert 'key="geom_group" value="0 1 2 4 5"' in sim                    # never the robot
    assert "/opt/g1/maze_sim.xml" in open("/opt/g1/maze.urdf", encoding="utf-8").read()


def test_the_pick_box_is_free_marked_and_seen_by_the_camera():
    """maps/pick.yaml: a free box with 4 X marks (2 bars each) on its face toward the robot,
    the marks visual only, nothing of it in the robot's hidden group 3."""
    import os
    import mujoco
    import pytest
    if not os.path.exists("/opt/g1/pick.xml"):
        pytest.skip("the scene is built into the image")
    m = mujoco.MjModel.from_xml_path("/opt/g1/pick.xml")
    b = m.body("pick_box").id
    assert m.jnt_type[m.body_jntadr[b]] == mujoco.mjtJoint.mjJNT_FREE
    geoms = [g for g in range(m.ngeom) if m.geom_bodyid[g] == b]
    marks = [g for g in geoms if m.geom(g).name.startswith("pick_box_x")]
    assert len(marks) == 8 and len(geoms) == 10                  # body, handles, 8 bars
    assert all(m.geom_contype[g] == 0 and m.geom_conaffinity[g] == 0 for g in marks)
    assert all(m.geom_pos[g][0] < -0.05 for g in marks)        # on the -x face, toward the robot
    assert all(m.geom_group[g] != 3 for g in geoms)
    assert abs(m.body_mass[b] - 0.6) < 1e-6                     # 0.5 box + 0.1 handles
    # the stand keyframe (every reset) puts the box back on the table
    k = m.key("stand").id
    q = m.key_qpos[k][m.jnt_qposadr[m.body_jntadr[b]]:][:3]
    assert abs(q[0] - 0.43) < 1e-6 and abs(q[2] - 0.8575) < 1e-6
    # the Inspire hands, solid; no rubber hand left
    for side in ("left", "right"):
        g = m.geom(f"{side}_inspire_palm").id
        assert m.body(m.geom_bodyid[g]).name == f"{side}_wrist_yaw_link"
        assert m.geom_contype[g] == 1 and m.geom_conaffinity[g] == 1 and m.geom_condim[g] == 4
    assert abs(m.geom_pos[m.geom("right_inspire_thumb").id][1] + m.geom_pos[m.geom("left_inspire_thumb").id][1]) < 1e-9
    assert not any("rubber" in m.mesh(m.geom_dataid[g]).name for g in range(m.ngeom) if m.geom_dataid[g] >= 0)

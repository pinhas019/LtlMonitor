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

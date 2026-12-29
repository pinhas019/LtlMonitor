"""policy_node's pure parts: the lab-network guard and the command vector order."""
import os

import pytest

import math

import numpy as np

from policy_node import (ARM_POSE, PoseHold, StandBalance, command_order, heading_velocity,
                         ros_guard, saturate)
from walk_policy import LEG_DEFAULT, LEG_JOINTS, POLICY_DT, WalkPolicy, gravity_in_body

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.mark.parametrize("env", [{}, {"ROS_DOMAIN_ID": "0", "ROS_LOCALHOST_ONLY": "1"},
                                 {"ROS_DOMAIN_ID": "42"},
                                 {"ROS_DOMAIN_ID": "42", "ROS_LOCALHOST_ONLY": "0"}])
def test_guard_refuses_lab_network(env):
    with pytest.raises(SystemExit):
        ros_guard(env)


def test_guard_allows_isolated_domain():
    ros_guard({"ROS_DOMAIN_ID": "42", "ROS_LOCALHOST_ONLY": "1"})


def test_controller_lists_every_leg_joint_once():
    order = command_order(os.path.join(HERE, "ros", "controllers.yaml"))
    assert len(order) == len(set(order)) == 27
    assert all(n in order for n in LEG_JOINTS)


def test_arm_pose_names_real_joints_mirrored():
    order = command_order(os.path.join(HERE, "ros", "controllers.yaml"))
    assert len(ARM_POSE) == 6 and all(n in order for n in ARM_POSE)
    assert ARM_POSE["left_shoulder_roll_joint"] == -ARM_POSE["right_shoulder_roll_joint"] > 0


def test_gravity_upright_is_minus_z():
    assert list(gravity_in_body([1, 0, 0, 0])) == [0, 0, -1]


def test_pose_hold_passes_commands_through_and_pulls_back_at_zero():
    h = PoseHold()
    assert h.command((0.3, 0.0, 0.1), 0, 0, 0) == (0.3, 0.0, 0.1)
    assert h.command((0, 0, 0), 1.0, 2.0, 0.0) == (0.0, 0.0, 0.0)          # holds here
    vx, vy, wz = h.command((0, 0, 0), 0.9, 2.0, math.pi / 2)                 # drifted -x, turned left
    assert vy == pytest.approx(-0.1) and abs(vx) < 1e-9                      # +x world = -y body
    assert wz == -PoseHold.MAX_W                                             # turn back, clipped
    assert h.command((0.2, 0, 0), 5, 5, 0) == (0.2, 0, 0) and h.held is None  # new command releases


def test_commands_saturate_at_the_trained_range():
    assert saturate((1.2, -0.3, -2.0)) == (1.0, -0.3, -1.0)


LEVEL, STILL = (0.0, 0.0, -1.0), (0.0, 0.0, 0.0)   # gravity in body, rates / velocities
POLICY = LEG_DEFAULT + 0.3                          # a recognisable policy output


def ramp_ticks(seconds):
    return round(seconds / POLICY_DT)


def test_stand_starts_standing_on_the_default_pose_with_the_ankle_bias():
    s = StandBalance()
    assert s.update(STILL, LEVEL, STILL, STILL[:2]) is False and s.standing
    out = s.targets(POLICY, LEVEL, STILL, STILL[:2])
    expect = LEG_DEFAULT.copy()
    expect[StandBalance.ANKLE_PITCH] += StandBalance.ANKLE_BIAS
    assert np.allclose(out, expect)   # the policy's output does not leak in


def test_stand_command_hands_back_once_and_ramps_to_the_policy():
    s = StandBalance()
    assert s.update((0.3, 0, 0), LEVEL, STILL, STILL[:2]) is True    # restart the gait
    assert s.update((0.3, 0, 0), LEVEL, STILL, STILL[:2]) is False
    for _ in range(ramp_ticks(StandBalance.RAMP_OUT_S)):
        out = s.targets(POLICY, LEVEL, STILL, STILL[:2])
    assert np.array_equal(out, POLICY)


def test_stand_entry_waits_for_zero_command_and_a_slow_body_then_ramps_from_frozen():
    s = StandBalance()
    for _ in range(ramp_ticks(StandBalance.RAMP_OUT_S)):                # walking
        s.update((0.3, 0, 0), LEVEL, STILL, STILL[:2])
        s.targets(POLICY, LEVEL, STILL, STILL[:2])
    s.update(STILL, LEVEL, STILL, (StandBalance.VEL_IN + 0.05, 0.0))   # still coasting
    assert not s.standing
    s.update(STILL, LEVEL, STILL, (0.0, StandBalance.VEL_IN / 2))
    assert s.standing
    first = s.targets(POLICY, LEVEL, STILL, STILL[:2])
    assert s.blend == pytest.approx(POLICY_DT / StandBalance.RAMP_IN_S)
    later = s.targets(POLICY + 1.0, LEVEL, STILL, STILL[:2])    # live output is ignored:
    assert np.all(later <= first + 1e-9)                       # it ramps from the frozen one
    for _ in range(ramp_ticks(StandBalance.RAMP_IN_S)):
        out = s.targets(POLICY + 1.0, LEVEL, STILL, STILL[:2])
    assert s.blend == 1.0 and out[StandBalance.ANKLE_PITCH[0]] == pytest.approx(
        LEG_DEFAULT[StandBalance.ANKLE_PITCH[0]] + StandBalance.ANKLE_BIAS)


def test_stand_push_hands_back_only_once_fully_standing():
    tilted = (StandBalance.TILT_OUT + 0.05, 0.0, -0.95)
    s = StandBalance()
    for _ in range(ramp_ticks(StandBalance.RAMP_OUT_S)):
        s.update((0.3, 0, 0), LEVEL, STILL, STILL[:2])
        s.targets(POLICY, LEVEL, STILL, STILL[:2])
    s.update(STILL, LEVEL, STILL, STILL[:2])
    s.targets(POLICY, LEVEL, STILL, STILL[:2])
    assert s.update(STILL, tilted, STILL, STILL[:2]) is False     # mid-ramp: no false alarm
    for _ in range(ramp_ticks(StandBalance.RAMP_IN_S)):
        s.targets(POLICY, LEVEL, STILL, STILL[:2])
    assert s.update(STILL, tilted, STILL, STILL[:2]) is True
    s = StandBalance()
    assert s.update(STILL, LEVEL, (StandBalance.RATE_OUT + 0.1, 0.0, 0.0), STILL[:2]) is True
    s = StandBalance()                                            # yaw rate alone is no push
    assert s.update(STILL, LEVEL, (0.0, 0.0, 3.0), STILL[:2]) is False


def test_stand_feedback_leans_against_tilt_and_sway():
    base = StandBalance().targets(POLICY, LEVEL, STILL, STILL[:2])
    fwd = StandBalance().targets(POLICY, (0.05, 0.0, -1.0), STILL, (0.1, 0.0))
    left = StandBalance().targets(POLICY, (0.0, 0.05, -1.0), STILL, (0.0, 0.1))
    ap, hr = StandBalance.ANKLE_PITCH, StandBalance.HIP_ROLL
    assert np.all(fwd[ap] > base[ap])                    # leaning / moving forward: toes down
    assert np.all(left[hr] > base[hr])
    others = [i for i in range(12) if i not in ap + hr]
    assert np.allclose(fwd[others], base[others]) and np.allclose(left[others], base[others])


def test_heading_velocity_rotates_world_into_heading():
    assert heading_velocity((0.0, 1.0), math.pi / 2) == pytest.approx((1.0, 0.0))
    assert heading_velocity((1.0, 0.0), math.pi / 2) == pytest.approx((0.0, -1.0))


def test_gait_restart_resets_the_phase_not_the_tick_count():
    p = WalkPolicy.__new__(WalkPolicy)   # no network: phase bookkeeping only
    p.ticks = p.clock = 30
    assert p.phase == pytest.approx((30 * POLICY_DT) % 0.8 / 0.8)
    p.restart_gait()
    assert p.phase == 0.0 and p.ticks == 30

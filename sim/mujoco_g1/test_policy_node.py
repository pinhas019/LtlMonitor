"""policy_node's pure parts: the lab-network guard and the command vector order."""
import os

import pytest

import math

from policy_node import ARM_POSE, PoseHold, command_order, ros_guard, saturate
from walk_policy import LEG_JOINTS, gravity_in_body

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

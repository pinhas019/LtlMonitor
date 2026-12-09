"""policy_node's pure parts: the lab-network guard and the command vector order."""
import os

import pytest

from policy_node import command_order, ros_guard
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


def test_gravity_upright_is_minus_z():
    assert list(gravity_in_body([1, 0, 0, 0])) == [0, 0, -1]

#!/usr/bin/env python3
"""The G1's onboard walking controller, played by Unitree's policy against the sim.

  DDS "loco" (lo, LOCO_DDS_DOMAIN)  <- robot/src/loco_server.py's LocoClient, unchanged
  /odom, /joint_states              -> WalkPolicy (50 Hz)
  /position_controller/commands     -> 27 joint targets (legs from the policy, arms down, rest 0)

Refuses ROS domain 0 and a non-localhost ROS graph: the sim never joins the lab's.
"""
import math
import os
import sys
import time

import numpy as np
import yaml

from loco_service import LocoState, serve
from walk_policy import LEG_DEFAULT, LEG_JOINTS, POLICY_DT, WalkPolicy, upright

HERE = os.path.dirname(os.path.abspath(__file__))
RESET_SERVICE = "/mujoco_ros2_control_node/reset_world"
READY_FILE = "/tmp/g1_policy_walking"
READY_AFTER_TICKS = 100  # 2 s at 50 Hz
# Arms down at the sides, as the real G1 walks (Unitree's arm pose). At 0 the elbows sit
# at 90 deg, forearms forward: the "handshake" look. Walks as well (3/3 offline runs).
ARM_POSE = {f"{s}_{j}_joint": v for s, sign in (("left", 1), ("right", -1))
            for j, v in (("shoulder_pitch", 0.3), ("shoulder_roll", 0.25 * sign), ("elbow", 0.97))}


class PoseHold:
    """Zero command -> hold the pose where it stopped. Unitree's policy never stops stepping
    and its steps wander (5.6 m in 3 min at zero command, 2026-12-10); the real G1 stands
    still. Feeds the policy a small body-frame velocity back toward the held pose.
    ponytail: P-only, fixed gains; tune KP_* / MAX_* if it oscillates or still creeps."""
    KP_XY, KP_YAW, MAX_V, MAX_W = 1.0, 1.0, 0.2, 0.3

    def __init__(self):
        self.held = None

    def command(self, cmd, x, y, yaw):
        """(vx, vy, wz) asked, world pose -> (vx, vy, wz) for the policy."""
        if any(abs(c) > 1e-3 for c in cmd):
            self.held = None
            return cmd
        if self.held is None:
            self.held = (x, y, yaw)
        hx, hy, hyaw = self.held
        c, s = math.cos(yaw), math.sin(yaw)
        ex, ey = hx - x, hy - y
        clip = lambda v, m: max(-m, min(m, v))  # noqa: E731
        return (clip(self.KP_XY * (c * ex + s * ey), self.MAX_V),
                clip(self.KP_XY * (-s * ex + c * ey), self.MAX_V),
                clip(self.KP_YAW * math.atan2(math.sin(hyaw - yaw), math.cos(hyaw - yaw)),
                     self.MAX_W))


# The policy's trained command range (unitree_rl_gym: lin_vel_x/y, ang_vel_yaw in [-1, 1]).
# The pc asks for up to 1.2 m/s, 2 rad/s; the real firmware saturates, it does not fault.
CMD_LIMIT = (1.0, 1.0, 1.0)


def saturate(cmd):
    return tuple(max(-m, min(m, float(c))) for c, m in zip(cmd, CMD_LIMIT))


def ros_guard(env):
    if env.get("ROS_DOMAIN_ID", "0") in ("", "0") or env.get("ROS_LOCALHOST_ONLY") != "1":
        raise SystemExit("refusing: set ROS_DOMAIN_ID != 0 and ROS_LOCALHOST_ONLY=1 "
                         "(domain 0 / LAN is the lab's, Thor and the G1 live there)")


def command_order(controllers_yaml):
    with open(controllers_yaml) as f:
        return yaml.safe_load(f)["position_controller"]["ros__parameters"]["joints"]


def main():
    ros_guard(os.environ)
    # A restarted (not recreated) container keeps /tmp: a ready file from the last run
    # would mark it healthy before the reset, and the monitor would start on a fallen robot.
    if os.path.exists(READY_FILE):
        os.remove(READY_FILE)
    import rclpy
    from nav_msgs.msg import Odometry
    from sensor_msgs.msg import JointState
    from mujoco_ros2_control_msgs.srv import ResetWorld
    from std_msgs.msg import Float64MultiArray, String

    order = command_order(os.environ.get("CONTROLLERS_YAML",
                                         os.path.join(HERE, "ros", "controllers.yaml")))
    leg_idx = [order.index(n) for n in LEG_JOINTS]
    targets = np.zeros(len(order))
    targets[leg_idx] = LEG_DEFAULT
    for name, v in ARM_POSE.items():
        targets[order.index(name)] = v
    policy_path, policy = os.environ.get("G1_POLICY", "/opt/g1/motion.pt"), None
    loco = LocoState()
    serve(loco, int(os.environ.get("LOCO_DDS_DOMAIN", "1")))

    rclpy.init()
    node = rclpy.create_node("g1_walk_policy")
    pub = node.create_publisher(Float64MultiArray, "/position_controller/commands", 10)
    # after a fall the reset teleports the robot to (0,0): the navigator re-snaps its origin
    # (as the sim does on a restart, ros/sim.launch.py) instead of steering to stale goals
    renav = node.create_publisher(String, "/path_manager/reset_odom_origin", 1)
    state = {}

    def on_joints(m):
        pos, vel = dict(zip(m.name, m.position)), dict(zip(m.name, m.velocity))
        state["q"] = np.array([pos[n] for n in LEG_JOINTS])
        state["dq"] = np.array([vel[n] for n in LEG_JOINTS])

    def on_odom(m):
        o, w = m.pose.pose.orientation, m.twist.twist.angular  # angular: body frame
        state["quat"] = np.array([o.w, o.x, o.y, o.z])
        state["xy"] = (m.pose.pose.position.x, m.pose.pose.position.y)
        state["yaw"] = math.atan2(2 * (o.w * o.z + o.x * o.y), 1 - 2 * (o.y * o.y + o.z * o.z))
        state["z"] = m.pose.pose.position.z
        state["ang"] = np.array([w.x, w.y, w.z])

    # The sim runs from launch, so the robot has fallen by the time this node is up.
    # Once the sim is publishing, put it back on the "stand" keyframe and start the
    # policy fresh from there.
    reset = node.create_client(ResetWorld, RESET_SERVICE)
    phase = {"reset": None}
    hold = PoseHold()

    late = {"t": None}

    def tick():
        nonlocal policy
        # The real G1's controller has its own computer; here the host's load can delay a
        # tick, and the policy then acts on a stale step. Say so: falls follow late ticks.
        now = time.monotonic()
        if late["t"] is not None and now - late["t"] > 1.5 * POLICY_DT and policy is not None:
            print(f"[policy] late tick: {1000 * (now - late['t']):.0f} ms", flush=True)
        late["t"] = now
        if policy is None:
            # Until the policy runs, command the keyframe's pose: the forward controller
            # otherwise holds its startup command and jolts the robot right after the reset.
            pub.publish(Float64MultiArray(data=targets.tolist()))
        if len(state) < 7 or not reset.service_is_ready():
            return  # sim not up yet
        if phase["reset"] is None:
            phase["reset"] = reset.call_async(ResetWorld.Request(keyframe="stand"))
            return
        if not phase["reset"].done():
            return
        if not phase["reset"].result().success:
            raise SystemExit(f"reset_world failed: {phase['reset'].result().message}")
        if policy is None:
            policy = WalkPolicy(policy_path)
            print("sim reset to 'stand'; policy walking", flush=True)
            return  # next tick reads post-reset state
        if policy.ticks >= READY_AFTER_TICKS and not upright(state["z"], state["quat"]):
            # Down. The real G1 damps and an operator lifts it; here: say when, where and
            # under which command, then reset to 'stand' and start the policy fresh
            # (PoseHold would otherwise "walk back" a robot lying on the floor).
            print(f"[policy] FELL after {policy.ticks * POLICY_DT:.1f} s: xy=({state['xy'][0]:.2f}, "
                  f"{state['xy'][1]:.2f}) z={state['z']:.2f} cmd={loco.velocity()} "
                  f"held={hold.held}; resetting to 'stand'", flush=True)
            policy, phase["reset"], hold.held = None, None, None
            targets[leg_idx] = LEG_DEFAULT   # not the fallen policy's last output
            return
        targets[leg_idx] = policy.step(state["ang"], state["quat"], state["q"], state["dq"],
                                       saturate(hold.command(loco.velocity(), *state["xy"],
                                                             state["yaw"])))
        pub.publish(Float64MultiArray(data=targets.tolist()))
        if policy.ticks == READY_AFTER_TICKS:
            if not upright(state["z"], state["quat"]):
                raise SystemExit("fell within 2 s of the reset; not marking ready")
            if os.path.exists(READY_FILE):
                renav.publish(String(data="sim-fall-reset"))
                print("standing again after the reset; navigator origin re-snapped", flush=True)
                return
            open(READY_FILE, "w").close()  # compose healthcheck: standing under the policy
            print("standing 2 s under the policy: ready", flush=True)

    node.create_subscription(JointState, "/joint_states", on_joints, 10)
    node.create_subscription(Odometry, "/odom", on_odom, 10)
    node.create_timer(POLICY_DT, tick)
    print("policy up: loco on DDS domain", os.environ.get("LOCO_DDS_DOMAIN", "1"), flush=True)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())

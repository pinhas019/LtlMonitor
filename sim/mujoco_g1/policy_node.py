#!/usr/bin/env python3
"""The G1's onboard walking controller, played by Unitree's policy against the sim.

  DDS "loco" (lo, LOCO_DDS_DOMAIN)  <- robot/src/loco_server.py's LocoClient, unchanged
  /odom, /joint_states              -> WalkPolicy (50 Hz)
  DDS rt/arm_sdk, rt/lowstate (same) <-> robot/src/arm_server.py, unchanged (arm_sdk.py):
                                       its arm/waist targets blended in by its handover weight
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
import arm_sdk
from walk_policy import LEG_DEFAULT, LEG_JOINTS, POLICY_DT, WalkPolicy, gravity_in_body, upright

HERE = os.path.dirname(os.path.abspath(__file__))
RESET_SERVICE = "/mujoco_ros2_control_node/reset_world"
READY_FILE = "/tmp/g1_policy_walking"
READY_AFTER_TICKS = 100  # 2 s at 50 Hz
STAND_Z = 0.793          # the stand keyframe's base height (make_scene.py), identity orientation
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


class StandBalance:
    """Zero command -> stand still, as the real G1's firmware does.

    Unitree's policy cannot stand: its gait clock never stops, and freezing or slowing
    the clock, blending or low-passing its targets all measured worse (2026-12-13). So at
    zero command, once the body has slowed below VEL_IN, the policy's targets are frozen
    and ramp to a stand (a foot still in the air is put down): the policy's default pose
    with feedback,
      ankle pitch += ANKLE_BIAS + KP_TILT * tilt_x + KD_RATE * pitch_rate + KV_X * v_x
      hip roll    += KP_HROLL * tilt_y + KV_Y * v_y
    The ankle bias is what makes it hold: the default pose puts the centre of mass ~5 cm
    ahead of the ankles (0.2 rad of sag on the 40 Nm/rad ankles); the earlier
    tilt-feedback attempt (README) had none. The velocity terms damp the sway after a stop.
    A command, or the tilt / body rate a push leaves, hands straight back to the policy,
    its gait clock restarted, which steps to recover, then stands again.
    It starts standing: the sim resets to the 'stand' keyframe, the default pose.
    ponytail: hand-tuned linear feedback on the IMU and body velocity, offline on maze.xml
    with arm armature; no CoM model, no stepping of its own (pushes go to the policy)."""
    KP_TILT, KD_RATE, ANKLE_BIAS, KV_X = 2.75, 0.15, 0.15, 0.3
    KP_HROLL, KV_Y = 1.0, 0.6
    RAMP_IN_S, RAMP_OUT_S = 0.3, 0.1
    # Entry on body speed alone: gating on the gait phase (feet down) or body rate
    # (the in-place gait twists ~1.5 rad/s in yaw) only delayed it, settling in > 2 s.
    VEL_IN = 0.1                    # m/s
    RATE_OUT, TILT_OUT = 1.2, 0.3   # roll/pitch rate rad/s; pelvis tilt |g_xy| ~ rad
    ANKLE_PITCH = [LEG_JOINTS.index(f"{s}_ankle_pitch_joint") for s in ("left", "right")]
    HIP_ROLL = [LEG_JOINTS.index(f"{s}_hip_roll_joint") for s in ("left", "right")]

    def __init__(self, dt=POLICY_DT):
        self.dt, self.standing, self.blend, self.frozen = dt, True, 1.0, LEG_DEFAULT.copy()

    def update(self, cmd, gravity, ang_vel, lin_vel):
        """Pick the mode for this tick (body-frame IMU, heading-frame velocity). True when
        the policy takes back over: the caller restarts its clock (a new gait cycle, as from
        the 'stand' keyframe)."""
        moving = any(abs(c) > 1e-3 for c in cmd)
        if self.standing:
            pushed = self.blend >= 1.0 and (
                math.hypot(gravity[0], gravity[1]) > self.TILT_OUT
                or math.hypot(ang_vel[0], ang_vel[1]) > self.RATE_OUT)
            if moving or pushed:
                self.standing = False
                return True
        elif not moving and math.hypot(lin_vel[0], lin_vel[1]) < self.VEL_IN:
            self.standing, self.frozen = True, None
        return False

    def targets(self, policy_targets, gravity, ang_vel, lin_vel):
        """Policy's leg targets -> the ones to send: ramped from the policy's (frozen at
        the stand entry) to the stand, and back to the policy's live ones on a hand-back."""
        policy_targets = np.asarray(policy_targets, dtype=float)
        if self.standing and self.frozen is None:
            self.frozen = policy_targets
        step = self.dt / self.RAMP_IN_S if self.standing else -self.dt / self.RAMP_OUT_S
        self.blend = min(1.0, max(0.0, round(self.blend + step, 9)))  # round: land on 0 / 1
        if self.blend == 0.0:
            return policy_targets
        stand = LEG_DEFAULT.copy()
        stand[self.ANKLE_PITCH] += (self.ANKLE_BIAS + self.KP_TILT * gravity[0]
                                    + self.KD_RATE * ang_vel[1] + self.KV_X * lin_vel[0])
        stand[self.HIP_ROLL] += self.KP_HROLL * gravity[1] + self.KV_Y * lin_vel[1]
        base = self.frozen if self.standing else policy_targets
        return (1.0 - self.blend) * base + self.blend * stand


def heading_velocity(v_world_xy, yaw):
    """/odom's twist linear is in the world frame: rotate it into the heading frame
    (x forward, y left), the frame StandBalance's velocity damping acts in."""
    c, s = math.cos(yaw), math.sin(yaw)
    return (c * v_world_xy[0] + s * v_world_xy[1], -s * v_world_xy[0] + c * v_world_xy[1])


# The policy's trained command range (unitree_rl_gym: lin_vel_x/y, ang_vel_yaw in [-1, 1]).
# The pc asks for up to 1.2 m/s, 2 rad/s; the real firmware saturates, it does not fault.
CMD_LIMIT = (1.0, 1.0, 1.0)


class Slew:
    """Rate-limit the commanded velocity, as the G1 firmware smooths its commands: the
    planner's step changes (0 -> 0.45 m/s, yaw -0.2 -> +1.0 rad/s in 1 s) during the
    policy's first steps felled the sim robot (2026-12-13, lidar AUTO).
    ponytail: limits are knobs (SIM_ACC_LIN m/s^2, SIM_ACC_YAW rad/s^2), not measured on
    the real firmware."""

    def __init__(self, acc_lin=None, acc_yaw=None, dt=None):
        lin = float(acc_lin if acc_lin is not None else os.environ.get("SIM_ACC_LIN", "1.0"))
        yaw = float(acc_yaw if acc_yaw is not None else os.environ.get("SIM_ACC_YAW", "2.0"))
        step = dt if dt is not None else POLICY_DT
        self.max_step, self.cmd = (lin * step, lin * step, yaw * step), (0.0, 0.0, 0.0)

    def __call__(self, want):
        self.cmd = tuple(c + max(-m, min(m, w - c)) for c, w, m in zip(self.cmd, want, self.max_step))
        return self.cmd


def saturate(cmd):
    return tuple(max(-m, min(m, float(c))) for c, m in zip(cmd, CMD_LIMIT))


def ros_guard(env):
    if env.get("ROS_DOMAIN_ID", "0") in ("", "0") or env.get("ROS_LOCALHOST_ONLY") != "1":
        raise SystemExit("refusing: set ROS_DOMAIN_ID != 0 and ROS_LOCALHOST_ONLY=1 "
                         "(domain 0 / LAN is the lab's, Thor and the G1 live there)")


def command_order(controllers_yaml):
    with open(controllers_yaml, encoding="utf-8") as f:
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
    from mujoco_ros2_control_msgs.msg import FreeJointState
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
    # rt/arm_sdk + rt/lowstate (arm_sdk.py), on the loco service's domain: the robot's own
    # arm_server drives the arms through the same weight handover as on the robot.
    arm = arm_sdk.ArmSdk()
    state = {}
    arm_sdk.serve(arm, lambda: ((state["pos"], state["vel_j"], state["quat"], state["ang"])
                                if "pos" in state and "quat" in state else None))

    rclpy.init()
    node = rclpy.create_node("g1_walk_policy")
    pub = node.create_publisher(Float64MultiArray, "/position_controller/commands", 10)
    # after a fall the reset teleports the robot to (0,0): the navigator re-snaps its origin
    # (as the sim does on a restart, ros/sim.launch.py) instead of steering to stale goals
    renav = node.create_publisher(String, "/path_manager/reset_odom_origin", 1)
    slew = Slew()
    asked = {"reset": None}   # "Reset robot" (viewer panel) or a new map from the sim

    def ask_reset(why):
        asked["reset"] = why
    # Any sim restart (a map from the panel, or the sim coming back after a crash) starts a
    # fresh robot: its clock starts over, so a backwards /clock asks for a reset. (The
    # latched /sim/mujoco_model missed a map switch once, 2026-12-13; the clock cannot.)
    from rosgraph_msgs.msg import Clock
    sim_t = {"last": None}

    def on_clock(m):
        t = m.clock.sec + 1e-9 * m.clock.nanosec
        if sim_t["last"] is not None and t < sim_t["last"] - 0.5:
            ask_reset(f"sim restarted at t={t:.1f} s")
        sim_t["last"] = t
    node.create_subscription(Clock, "/clock", on_clock, 10)
    node.create_subscription(String, "/sim/reset_robot", lambda m: ask_reset(m.data or "panel"), 1)

    def send():
        # every upper-body target through the arm_sdk weight (0 = these, the loco side's)
        pub.publish(Float64MultiArray(data=arm.blend(order, targets.tolist())))

    def on_joints(m):
        pos, vel = dict(zip(m.name, m.position)), dict(zip(m.name, m.velocity))
        state["pos"], state["vel_j"] = pos, vel
        state["q"] = np.array([pos[n] for n in LEG_JOINTS])
        state["dq"] = np.array([vel[n] for n in LEG_JOINTS])

    def on_odom(m):
        o, w = m.pose.pose.orientation, m.twist.twist.angular  # angular: body frame
        v = m.twist.twist.linear                                  # linear: world frame
        state["vel"] = (v.x, v.y)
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
    hold, stand = PoseHold(), None

    late = {"t": None}

    def tick():
        nonlocal policy, stand
        # The real G1's controller has its own computer; here the host's load can delay a
        # tick, and the policy then acts on a stale step. Say so: falls follow late ticks.
        now = time.monotonic()
        if late["t"] is not None and now - late["t"] > 1.5 * POLICY_DT and policy is not None:
            print(f"[policy] late tick: {1000 * (now - late['t']):.0f} ms", flush=True)
        late["t"] = now
        if policy is None:
            # Until the policy runs, command the keyframe's pose: the forward controller
            # otherwise holds its startup command and jolts the robot right after the reset.
            send()
        # first: a reset call sent to a sim that then restarted never answers
        if asked["reset"] is not None:
            print(f"[policy] reset asked ({asked['reset']}): back to 'stand'", flush=True)
            asked["reset"], phase["reset"], policy, hold.held = None, None, None, None
            slew.cmd = (0.0, 0.0, 0.0)
            targets[leg_idx] = LEG_DEFAULT
            return
        if len(state) < 8 or not reset.service_is_ready():
            return  # sim not up yet
        if phase["reset"] is None:
            # The keyframe restores positions but NOT velocities: after a fall the joints
            # kept spinning (ankles 8-10 rad/s right after the teleport, 2026-12-13) and the
            # robot toppled again within 0.5 s. Zero every joint's and the base's velocity.
            req = ResetWorld.Request(keyframe="stand")
            req.state_overrides.joint_states.name = list(order)
            req.state_overrides.joint_states.velocity = [0.0] * len(order)
            base = FreeJointState()
            base.name = "pelvis"
            base.pose.header.frame_id = "world"
            base.pose.pose.position.z = STAND_Z
            req.state_overrides.free_joints = [base]
            phase["reset"] = reset.call_async(req)
            return
        if not phase["reset"].done():
            return
        if not phase["reset"].result().success:
            raise SystemExit(f"reset_world failed: {phase['reset'].result().message}")
        if policy is None:
            if not upright(state["z"], state["quat"]):
                return   # state still from before the reset: wait for the upright robot
            policy, stand = WalkPolicy(policy_path), StandBalance()  # stands on the keyframe
            print("sim reset to 'stand'; policy walking", flush=True)
            return  # next tick reads post-reset state
        # The console's FSM (lib/g1_mode.py over the loco service): only 500/801/802 walk.
        posture = loco.posture()
        if posture != "walk":
            # lock: the stand pose, stiff, no balance. damp/zero: each leg's target is where
            # it is, so only the joints' damping acts and the robot sags, as the real G1 does.
            # ponytail: zero = damp here (position actuators cannot drop their KD); arms keep
            # their pose. Lying down in damp is expected: no fall reset.
            targets[leg_idx] = LEG_DEFAULT if posture == "lock" else state["q"]
            send()
            if phase.get("posture") != posture:
                print(f"[policy] fsm {loco.fsm_id}: {posture}, policy paused", flush=True)
            phase["posture"] = posture
            return
        if phase.get("posture") not in (None, "walk"):
            # back to walking from damp/zero/lock: stand up as the real G1's FSM 500 does
            # (here: the reset to 'stand' and a fresh policy)
            print(f"[policy] fsm {loco.fsm_id}: walk again; resetting to 'stand'", flush=True)
            phase["posture"] = "walk"
            policy, phase["reset"], hold.held = None, None, None
            targets[leg_idx] = LEG_DEFAULT
            return
        phase["posture"] = "walk"
        if policy.ticks >= READY_AFTER_TICKS and not upright(state["z"], state["quat"]):
            # Down. The real G1 damps and an operator lifts it; here: say when, where and
            # under which command, then reset to 'stand' and start the policy fresh
            # (PoseHold would otherwise "walk back" a robot lying on the floor).
            print(f"[policy] FELL after {policy.ticks * POLICY_DT:.1f} s: xy=({state['xy'][0]:.2f}, "
                  f"{state['xy'][1]:.2f}) z={state['z']:.2f} cmd={loco.velocity()} "
                  f"held={hold.held}; resetting to 'stand'", flush=True)
            policy, phase["reset"], hold.held = None, None, None
            slew.cmd = (0.0, 0.0, 0.0)
            targets[leg_idx] = LEG_DEFAULT   # not the fallen policy's last output
            return
        # standing up after a reset: no walking until it stands (2 s), as on the robot;
        # then the commands, smoothed (Slew)
        cmd = slew(loco.velocity() if policy.ticks >= READY_AFTER_TICKS else (0.0, 0.0, 0.0))
        g = gravity_in_body(state["quat"])
        vel = heading_velocity(state["vel"], state["yaw"])
        if stand.update(cmd, g, state["ang"], vel):
            policy.restart_gait()
        legs = policy.step(state["ang"], state["quat"], state["q"], state["dq"],
                           saturate(hold.command(cmd, *state["xy"], state["yaw"])))
        targets[leg_idx] = stand.targets(legs, g, state["ang"], vel)
        send()
        if policy.ticks == READY_AFTER_TICKS:
            if not upright(state["z"], state["quat"]):
                if not os.path.exists(READY_FILE):   # the first start: a broken sim, say so
                    raise SystemExit("fell within 2 s of the reset; not marking ready")
                err = np.abs(targets[leg_idx] - state["q"])
                print(f"[policy] fell again while standing up: z={state['z']:.2f} "
                      f"g={np.round(gravity_in_body(state['quat']), 2).tolist()} max|target-q|="
                      f"{err.max():.2f} rad ({LEG_JOINTS[int(err.argmax())]}), posture "
                      f"{loco.posture()}; resetting to 'stand'", flush=True)
                policy, phase["reset"], hold.held = None, None, None
                slew.cmd = (0.0, 0.0, 0.0)
                targets[leg_idx] = LEG_DEFAULT
                return
            if os.path.exists(READY_FILE):
                renav.publish(String(data="sim-fall-reset"))
                print("standing again after the reset; navigator origin re-snapped", flush=True)
                return
            open(READY_FILE, "w", encoding="utf-8").close()  # compose healthcheck: standing under the policy
            print("standing 2 s under the policy: ready", flush=True)

    # depth 1: the newest state only. With depth 10 a loaded host left the policy working
    # through old messages: after a reset it still read the fallen robot, its tilt feedback
    # kicked the upright one over, and every reset fell again (2026-12-13).
    # BEST_EFFORT: a RELIABLE depth-1 reader of the 450 Hz /odom got 2 Hz (the writer
    # waits for acks); best effort delivers ~260 Hz (measured 2026-12-13).
    from rclpy.qos import QoSProfile, ReliabilityPolicy
    newest = QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT)
    node.create_subscription(JointState, "/joint_states", on_joints, newest)
    node.create_subscription(Odometry, "/odom", on_odom, newest)
    # Warm the TorchScript net (its first calls are slow) before the first reset.
    warm = WalkPolicy(policy_path)
    for _ in range(5):
        warm.step(np.zeros(3), np.array([1.0, 0, 0, 0]), LEG_DEFAULT, np.zeros(12), (0.0, 0.0, 0.0))
    node.create_timer(POLICY_DT, tick)
    print("policy up: loco on DDS domain", os.environ.get("LOCO_DDS_DOMAIN", "1"), flush=True)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())

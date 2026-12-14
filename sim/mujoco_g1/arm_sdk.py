"""The G1's low-level arm channel, answered by the sim instead of the robot's firmware.

The robot's arm_server (robot release, src/arm_server.py, unchanged) reads rt/lowstate and
writes rt/arm_sdk (unitree_hg LowCmd_): per-motor q/kp/kd/tau for the waist (12-14) and the
arms (15-28), and in motor_cmd[29].q the handover WEIGHT: 0 = the locomotion controller
owns the arms, 1 = arm_sdk does, ramped in between. Here the locomotion controller is
policy_node (ARM_POSE, waist 0): the weight blends its upper-body targets with arm_sdk's,
as the firmware blends. ArmSdk is pure (injected clock); serve() is the DDS shell, on the
loco service's domain and loopback.

ponytail: the sim's position actuators keep their own kp/kd (make_scene.py); the commanded
kp/kd/tau are not applied. A command older than STALE_S counts as weight 0 (the firmware's
behaviour when the sender dies is not measured; arm_server ramps to 0 on every exit).
"""
import threading
import time

# unitree_hg motor order (29 dof); the sim's MJCF locks waist roll/pitch (13, 14): they
# read 0 and their commands are ignored.
G1_MOTORS = (
    [f"left_{j}_joint" for j in ("hip_pitch", "hip_roll", "hip_yaw", "knee", "ankle_pitch", "ankle_roll")]
    + [f"right_{j}_joint" for j in ("hip_pitch", "hip_roll", "hip_yaw", "knee", "ankle_pitch", "ankle_roll")]
    + ["waist_yaw_joint", "waist_roll_joint", "waist_pitch_joint"]
    + [f"{s}_{j}_joint" for s in ("left", "right")
       for j in ("shoulder_pitch", "shoulder_roll", "shoulder_yaw", "elbow",
                 "wrist_roll", "wrist_pitch", "wrist_yaw")])
UPPER = range(12, 29)        # what rt/arm_sdk may command: waist + arms
WEIGHT_MOTOR = 29
STALE_S = 0.5


class ArmSdk:
    """rt/arm_sdk's latest command and the weight blend; rt/lowstate's content."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._q, self._w, self._t = {}, 0.0, None
        self.logged_w = 0.0

    def on_cmd(self, motor_q, weight):
        """motor_q: the 35 (or 29+) motor_cmd q's; weight: motor_cmd[29].q."""
        w = min(1.0, max(0.0, float(weight)))
        with self._lock:
            self._q = {G1_MOTORS[i]: float(motor_q[i]) for i in UPPER}
            self._w, self._t = w, self._clock()

    def weight(self):
        with self._lock:
            fresh = self._t is not None and self._clock() - self._t < STALE_S
            return self._w if fresh else 0.0

    def blend(self, names, targets):
        """The loco controller's targets (names[i] -> targets[i]) -> what the joints get:
        (1 - w) * loco + w * arm_sdk for every upper-body joint the sim has."""
        w = self.weight()
        if w <= 0.0:
            return list(targets)
        with self._lock:
            q = dict(self._q)
        return [(1.0 - w) * t + w * q[n] if n in q else t for n, t in zip(names, targets)]

    @staticmethod
    def lowstate(pos, vel):
        """joint name -> q, dq (the sim's /joint_states) -> 29 (q, dq) in motor order;
        a joint the sim does not have reads 0."""
        return [(pos.get(n, 0.0), vel.get(n, 0.0)) for n in G1_MOTORS]


def serve(arm, state, hz=500.0):
    """DDS shell, after loco_service.serve (which initialised the channel factory on lo):
    rt/arm_sdk -> arm.on_cmd; rt/lowstate <- state() = (pos, vel, quat wxyz, gyro) at hz."""
    from unitree_sdk2py.core.channel import ChannelPublisher, ChannelSubscriber
    from unitree_sdk2py.idl.default import unitree_hg_msg_dds__LowState_
    from unitree_sdk2py.idl.unitree_hg.msg.dds_ import LowCmd_, LowState_

    def on_cmd(msg):
        arm.on_cmd([m.q for m in msg.motor_cmd], msg.motor_cmd[WEIGHT_MOTOR].q)
        w = arm.weight()
        if abs(w - arm.logged_w) >= 0.25 or (w in (0.0, 1.0) and w != arm.logged_w):
            print(f"[arm_sdk] weight {w:.2f}", flush=True)
            arm.logged_w = w

    sub = ChannelSubscriber("rt/arm_sdk", LowCmd_)
    sub.Init(on_cmd, 10)
    pub = ChannelPublisher("rt/lowstate", LowState_)
    pub.Init()
    msg = unitree_hg_msg_dds__LowState_()

    def loop():
        period = 1.0 / hz
        while True:
            s = state()
            if s is not None:
                pos, vel, quat, gyro = s
                for i, (q, dq) in enumerate(ArmSdk.lowstate(pos, vel)):
                    msg.motor_state[i].q, msg.motor_state[i].dq = q, dq
                msg.imu_state.quaternion = [float(x) for x in quat]
                msg.imu_state.gyroscope = [float(x) for x in gyro]
                msg.tick = (msg.tick + 1) & 0xFFFFFFFF
                pub.Write(msg)
            time.sleep(period)
    threading.Thread(target=loop, daemon=True, name="lowstate").start()
    return sub, pub

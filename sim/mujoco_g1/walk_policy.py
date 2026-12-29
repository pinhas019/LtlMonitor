"""Unitree's pretrained G1 leg policy (unitree_rl_gym motion.pt), ROS-free.

Observation layout, scales and the 50 Hz rate mirror
unitree_rl_gym/deploy/deploy_mujoco/deploy_mujoco.py + configs/g1.yaml. The PD the
policy expects runs inside the sim (make_scene.py's position actuators); this class
only turns state into the 12 leg joint targets.
"""
import functools
import math

import numpy as np
import torch

LEG_JOINTS = [f"{s}_{j}_joint" for s in ("left", "right")
              for j in ("hip_pitch", "hip_roll", "hip_yaw", "knee", "ankle_pitch", "ankle_roll")]
LEG_DEFAULT = np.array([-0.1, 0.0, 0.0, 0.3, -0.2, 0.0] * 2)
ANG_VEL_SCALE, DOF_VEL_SCALE, ACTION_SCALE = 0.25, 0.05, 0.25
CMD_SCALE = np.array([2.0, 2.0, 0.25])
POLICY_DT, GAIT_PERIOD = 0.02, 0.8


def gravity_in_body(q_wxyz):
    w, x, y, z = q_wxyz
    return np.array([2 * (-z * x + w * y), -2 * (z * y + w * x), 1 - 2 * (w * w + z * z)])


def upright(z, q_wxyz):
    return z > 0.5 and gravity_in_body(q_wxyz)[2] < -0.8


@functools.lru_cache(maxsize=None)
def _load(path):
    """One TorchScript module per process: every reset builds a WalkPolicy, and a fresh
    module's first calls took ~340 ms on a loaded host while the robot fell (2026-12-13)."""
    return torch.jit.load(path, map_location="cpu")


class WalkPolicy:
    def __init__(self, path):
        # One thread: the net is a small MLP; torch's default pool spun 4 cores at 400%
        # and starved the sim on a loaded host (the robot fell, 2026-12-10).
        torch.set_num_threads(1)
        self.net = _load(path)
        self.action = np.zeros(12)
        self.ticks = 0   # steps since start (the node's ready / fall timing)
        self.clock = 0   # steps since the gait cycle (re)started: the phase input

    @property
    def phase(self):
        """Gait clock in [0, 1) for the next step: both feet are down near 0 and 0.5."""
        return (self.clock * POLICY_DT) % GAIT_PERIOD / GAIT_PERIOD

    def restart_gait(self):
        """Begin a new gait cycle at the next step, as from the 'stand' keyframe."""
        self.clock = 0

    def step(self, ang_vel_body, q_wxyz, leg_q, leg_dq, cmd):
        """One 50 Hz tick -> 12 leg position targets (rad)."""
        phase = self.phase
        obs = np.concatenate([
            np.asarray(ang_vel_body) * ANG_VEL_SCALE, gravity_in_body(q_wxyz),
            np.asarray(cmd) * CMD_SCALE, np.asarray(leg_q) - LEG_DEFAULT,
            np.asarray(leg_dq) * DOF_VEL_SCALE, self.action,
            [math.sin(2 * math.pi * phase), math.cos(2 * math.pi * phase)],
        ]).astype(np.float32)
        with torch.no_grad():
            self.action = self.net(torch.from_numpy(obs).unsqueeze(0)).numpy().squeeze(0)
        self.ticks += 1
        self.clock += 1
        return self.action * ACTION_SCALE + LEG_DEFAULT

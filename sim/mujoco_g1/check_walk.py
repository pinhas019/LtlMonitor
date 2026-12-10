#!/usr/bin/env python3
"""Hard criterion for the generated scene + policy, no ROS: stand 10 s, walk >= 1 m in 5 s.

Steps raw MuJoCo the way mujoco_ros2_control does (position actuators hold the targets
between 50 Hz policy ticks). Run at image build, so a scene that cannot walk never ships.

    python3 check_walk.py <scene.xml> <motion.pt>
"""
import sys

import mujoco
import numpy as np

from walk_policy import LEG_DEFAULT, LEG_JOINTS, POLICY_DT, WalkPolicy, upright


def main(scene, policy_path, stand_s=10.0, walk_s=5.0, vx=0.5, min_dist=1.0):
    m = mujoco.MjModel.from_xml_path(scene)
    d = mujoco.MjData(m)
    jid = [mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, n) for n in LEG_JOINTS]
    qadr, vadr = m.jnt_qposadr[jid], m.jnt_dofadr[jid]
    act = [int(np.flatnonzero(m.actuator_trnid[:, 0] == j)[0]) for j in jid]
    d.qpos[qadr] = LEG_DEFAULT
    d.ctrl[act] = LEG_DEFAULT
    mujoco.mj_forward(m, d)
    pol, per_tick = WalkPolicy(policy_path), round(POLICY_DT / m.opt.timestep)

    def run(seconds, cmd):
        for _ in range(int(seconds / POLICY_DT)):
            d.ctrl[act] = pol.step(d.qvel[3:6], d.qpos[3:7], d.qpos[qadr], d.qvel[vadr], cmd)
            for _ in range(per_tick):
                mujoco.mj_step(m, d)
            assert upright(d.qpos[2], d.qpos[3:7]), f"fell at t={d.time:.2f}s cmd={cmd}"

    run(stand_s, (0.0, 0.0, 0.0))
    start = d.qpos[:2].copy()
    run(walk_s, (vx, 0.0, 0.0))
    dist = float(np.linalg.norm(d.qpos[:2] - start))
    print(f"stood {stand_s}s, walked {dist:.2f} m in {walk_s}s at vx={vx}")
    assert dist >= min_dist, f"walked only {dist:.2f} m"
    print("PASS")


if __name__ == "__main__":
    main(*sys.argv[1:3])

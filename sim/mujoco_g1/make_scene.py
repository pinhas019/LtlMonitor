#!/usr/bin/env python3
"""Unitree's G1 MJCF -> the scene mujoco_ros2_control loads (run once, at image build).

Edits, all on Unitree's file via MjSpec, nothing hand-copied:
  * motors -> MuJoCo position actuators with the walking policy's KP/KD, so the PD the
    policy expects runs natively inside the sim (no PID kick, no hand-written loop);
  * the training model's leg-joint armature/damping/frictionloss (without them the
    policy falls within ~1 s; found in TRAV-pp-legs sim_scene.py);
  * an RGB-D camera at the G1's own head camera mount (Unitree URDF d435_joint on
    torso_link: xyz 0.0576 0.0175 0.4299, pitch 0.8308 rad = 47.6 deg down), 640x480 like
    the real color stream. Its color is what the pc's Depth Anything sees; its rendered
    depth is ground truth only (/sim/camera/depth), nothing plans on it;
  * robot geoms -> group 3, which the camera plugin does not render, so the depth cloud
    sees the world, not the robot's own legs;
  * static obstacles from scene.yaml (or maze.yaml: the maze scene).

    python3 make_scene.py <g1_29dof_lock_waist_rev_1_0.xml> <scene.yaml> <out.xml> <out.urdf>
"""
import math
import sys

import mujoco
import yaml

LEG_JOINTS = [f"{s}_{j}_joint" for s in ("left", "right")
              for j in ("hip_pitch", "hip_roll", "hip_yaw", "knee", "ankle_pitch", "ankle_roll")]
LEG_KP = [100.0, 100.0, 100.0, 150.0, 40.0, 40.0] * 2
LEG_KD = [2.0, 2.0, 2.0, 4.0, 2.0, 2.0] * 2
LEG_DEFAULT = [-0.1, 0.0, 0.0, 0.3, -0.2, 0.0] * 2
UPPER_KP, UPPER_KD = 200.0, 5.0          # waist + arms held at 0
LEG_ARMATURE, LEG_DAMPING, LEG_FRICTIONLOSS = 0.01, 0.001, 0.1
ROBOT_GEOM_GROUP = 3                     # mjv_defaultOption draws 0-2 only
CAMERA = dict(body="torso_link", pos=(0.0576235, 0.01753, 0.42987), pitch_deg=47.6,
              fovy_deg=55.0, resolution=(640, 480))  # D435 color 4:3: ~69 deg hfov


def build(src, cfg):
    spec = mujoco.MjSpec.from_file(src)
    spec.option.timestep = 0.002
    gains = dict(zip(LEG_JOINTS, zip(LEG_KP, LEG_KD)))
    for j in spec.joints:
        if j.name in gains:
            j.armature, j.frictionloss = LEG_ARMATURE, LEG_FRICTIONLOSS
            j.damping = [LEG_DAMPING, 0.0, 0.0]
    for a in spec.actuators:
        kp, kd = gains.get(a.target, (UPPER_KP, UPPER_KD))
        a.set_to_position(kp=kp, kv=kd)
        a.ctrllimited = mujoco.mjtLimited.mjLIMITED_FALSE  # targets, not torques
    for g in spec.geoms:
        if g.parent != spec.worldbody:
            g.group = ROBOT_GEOM_GROUP
    th = math.radians(CAMERA["pitch_deg"])
    cam = spec.body(CAMERA["body"]).add_camera(
        name="camera", pos=CAMERA["pos"], fovy=CAMERA["fovy_deg"],
        resolution=CAMERA["resolution"])
    cam.alt.type = mujoco.mjtOrientation.mjORIENTATION_XYAXES
    cam.alt.xyaxes = [0, -1, 0, math.sin(th), 0, math.cos(th)]  # looks along -z = fwd, tipped down
    # Walls are lit from above only: their sides render near black, and Depth Anything
    # (and an operator) cannot see them. Emission shows their own colour.
    for ob in cfg.get("obstacles", []):
        mat = spec.add_material(name=f"{ob['name']}_mat", rgba=ob.get("rgba", [0.8, 0.4, 0.2, 1]),
                                emission=cfg.get("wall_emission", 0.5))
        spec.worldbody.add_geom(name=ob["name"], type=mujoco.mjtGeom.mjGEOM_BOX,
                                pos=ob["pos"], size=ob["size"], material=mat.name)
    # "stand": legs at the policy's default pose, targets matching, so the sim starts
    # in the pose the policy was trained from instead of straight-legged.
    m = spec.compile()
    qpos, ctrl = m.qpos0.copy(), [0.0] * m.nu
    for i, a in enumerate(spec.actuators):
        if a.target in LEG_JOINTS:
            qpos[m.jnt_qposadr[m.joint(a.target).id]] = LEG_DEFAULT[LEG_JOINTS.index(a.target)]
            ctrl[i] = LEG_DEFAULT[LEG_JOINTS.index(a.target)]
    spec.add_key(name="stand", qpos=qpos.tolist(), ctrl=ctrl)
    return spec


def control_urdf(spec, scene_path):
    """robot_description for mujoco_ros2_control: one position joint per actuator.
    The MJCF is the model; this only declares the ros2_control interfaces."""
    joints = "".join(
        f'<joint name="{a.target}"><command_interface name="position"/>'
        f'<state_interface name="position"/><state_interface name="velocity"/></joint>\n'
        for a in spec.actuators)
    return f"""<?xml version="1.0"?>
<robot name="g1"><link name="pelvis"/>
<ros2_control name="MujocoSystem" type="system">
<hardware><plugin>mujoco_ros2_control/MujocoSystemInterface</plugin>
<param name="mujoco_model">{scene_path}</param>
<param name="headless">true</param>
<param name="initial_keyframe">stand</param>
<param name="odom_topic">/odom</param>
</hardware>
{joints}</ros2_control></robot>
"""


def main(src, cfg_path, out, urdf_out):
    with open(cfg_path) as f:
        spec = build(src, yaml.safe_load(f) or {})
    spec.compile()  # fail the image build, not the sim start, on a bad edit
    with open(out, "w") as f:
        f.write(spec.to_xml())
    with open(urdf_out, "w") as f:
        f.write(control_urdf(spec, out))


if __name__ == "__main__":
    main(*sys.argv[1:])

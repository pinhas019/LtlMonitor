#!/usr/bin/env python3
"""Unitree's G1 MJCF -> the scene mujoco_ros2_control loads (run once, at image build).

Edits, all on Unitree's file via MjSpec, nothing hand-copied:
  * motors -> MuJoCo position actuators with the walking policy's KP/KD, so the PD the
    policy expects runs natively inside the sim (no PID kick, no hand-written loop);
  * the training model's leg-joint armature/damping/frictionloss (without them the
    policy falls within ~1 s; found in TRAV-pp-legs sim_scene.py);
  * an RGB-D camera at the real G1 head D435i's hand-eye calibration (pelvis frame, xyz
    0.0397 0.0343 0.4848, rpy -0.11 47.54 1.46 deg; config pick_place.yaml), 640x480 like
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
# The real G1 head D435i's HAND-EYE CALIBRATION (config pc/pick_place.yaml
# cameras.g1_head.mount, 2026-11-16, residual 2.4 mm): camera optical frame in the pelvis
# frame at zero waist (the waist is locked here), rpy as the pc's cameras.fixed_mount
# builds it: Rz(yaw) Ry(pitch) Rx(roll), pitch positive = nose down.
CAMERA = dict(body="pelvis", pos=(0.0397, 0.0343, 0.4848), rpy_deg=(-0.11, 47.54, 1.46),
              fovy_deg=55.0, resolution=(640, 480))  # D435 color 4:3: ~69 deg hfov


def optical_xyaxes(rpy_deg):
    """fixed_mount's rotation -> MuJoCo camera xyaxes. Optical: x right, y down, z forward;
    a MuJoCo camera looks along -z with y up, so its x = optical x, its y = -optical y."""
    r, p, y = (math.radians(a) for a in rpy_deg)
    cr, sr, cp, sp, cy, sy = math.cos(r), math.sin(r), math.cos(p), math.sin(p), math.cos(y), math.sin(y)
    R = [[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
         [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
         [-sp, cp * sr, cp * cr]]
    S = [[0, 0, 1], [-1, 0, 0], [0, -1, 0]]  # optical axes in the body frame (columns)
    M = [[sum(R[i][k] * S[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    return [M[i][0] for i in range(3)] + [-M[i][1] for i in range(3)]


def build(src, cfg):
    spec = mujoco.MjSpec.from_file(src)
    spec.option.timestep = 0.002
    gains = dict(zip(LEG_JOINTS, zip(LEG_KP, LEG_KD)))
    for j in spec.joints:
        if j.name in gains:
            j.armature, j.frictionloss = LEG_ARMATURE, LEG_FRICTIONLOSS
            j.damping = [LEG_DAMPING, 0.0, 0.0]
        elif j.type == mujoco.mjtJoint.mjJNT_HINGE:
            # Rotor inertia on the waist/arms too: without it the 200/5 PD on the ~5e-5
            # kg m^2 wrists is unstable under Euler, they buzz at ~85 rad/s RMS and shake
            # the whole robot (0.45 rad/s yaw-rate RMS on a held stand; 0 with it).
            j.armature = LEG_ARMATURE
    for a in spec.actuators:
        kp, kd = gains.get(a.target, (UPPER_KP, UPPER_KD))
        a.set_to_position(kp=kp, kv=kd)
        a.ctrllimited = mujoco.mjtLimited.mjLIMITED_FALSE  # targets, not torques
    for g in spec.geoms:
        if g.parent != spec.worldbody:
            g.group = ROBOT_GEOM_GROUP
    cam = spec.body(CAMERA["body"]).add_camera(
        name="camera", pos=CAMERA["pos"], fovy=CAMERA["fovy_deg"],
        resolution=CAMERA["resolution"])
    cam.alt.type = mujoco.mjtOrientation.mjORIENTATION_XYAXES
    cam.alt.xyaxes = optical_xyaxes(CAMERA["rpy_deg"])
    # Walls are lit from above only: their sides render near black, and Depth Anything
    # (and an operator) cannot see them. Emission shows their own colour.
    # Obstacles: box (size = half extents) or cylinder (size = [radius, half height]),
    # optional yaw_deg. The map's floor colours (floor: [rgb1, rgb2]) recolour the checker.
    shapes = {"box": mujoco.mjtGeom.mjGEOM_BOX, "cylinder": mujoco.mjtGeom.mjGEOM_CYLINDER}
    for ob in cfg.get("obstacles", []):
        mat = spec.add_material(name=f"{ob['name']}_mat", rgba=ob.get("rgba", [0.8, 0.4, 0.2, 1]),
                                emission=ob.get("emission", cfg.get("wall_emission", 0.5)))
        yaw = math.radians(ob.get("yaw_deg", 0.0))
        spec.worldbody.add_geom(name=ob["name"], type=shapes[ob.get("type", "box")],
                                pos=ob["pos"], size=ob["size"], material=mat.name,
                                quat=[math.cos(yaw / 2), 0, 0, math.sin(yaw / 2)])
    if "floor" in cfg:
        tex = next(t for t in spec.textures if t.name == "groundplane")
        tex.rgb1, tex.rgb2 = cfg["floor"]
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

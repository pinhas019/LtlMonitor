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
    depth is the D435i's aligned depth topic, which the box pick reads;
  * robot geoms -> group 3, which the camera plugin does not render, so the depth cloud
    sees the world, not the robot's own legs;
  * static obstacles from scene.yaml (or maze.yaml: the maze scene).

    python3 make_scene.py <g1_29dof_lock_waist_rev_1_0.xml> <scene.yaml> <out.xml> <out.urdf>
"""
import math
import sys

import os
import numpy as np
import mujoco
import yaml

LEG_JOINTS = [f"{s}_{j}_joint" for s in ("left", "right")
              for j in ("hip_pitch", "hip_roll", "hip_yaw", "knee", "ankle_pitch", "ankle_roll")]
LEG_KP = [100.0, 100.0, 100.0, 150.0, 40.0, 40.0] * 2
LEG_KD = [2.0, 2.0, 2.0, 4.0, 2.0, 2.0] * 2
LEG_DEFAULT = [-0.1, 0.0, 0.0, 0.3, -0.2, 0.0] * 2
UPPER_KP, UPPER_KD = 200.0, 5.0          # the waist (yaw; roll/pitch are locked in this MJCF)
# The arms at the gains the robot's arm_server commands on rt/arm_sdk (ARM_KP, ARM_KD): the
# pick's touch-to-close reads contact as the arm lagging its command (8 mm), which needs the
# robot's soft arms; at 200/5 a hand pushed the box 3 cm without the lag showing (2026-12-14).
# ponytail: the same gains under the walking controller (weight 0), whose own are not known.
ARM_KP, ARM_KD = 60.0, 1.5
# Arms down at the sides, as the real G1 walks (Unitree's arm pose): the walking side's arm
# targets (policy_node) and the stand keyframe. At 0 the elbows sit at 90 deg, forearms
# forward: the "handshake" look.
ARM_POSE = {f"{s}_{j}_joint": v for s, sign in (("left", 1), ("right", -1))
            for j, v in (("shoulder_pitch", 0.3), ("shoulder_roll", 0.25 * sign), ("elbow", 0.97))}
ARM_PARTS = ("shoulder", "elbow", "wrist")
LEG_ARMATURE, LEG_DAMPING, LEG_FRICTIONLOSS = 0.01, 0.001, 0.1
ROBOT_GEOM_GROUP = 3                     # mjv_defaultOption draws 0-2 only
# The real G1 head D435i's HAND-EYE CALIBRATION (config pc/pick_place.yaml
# cameras.g1_head.mount, 2026-11-16, residual 2.4 mm): camera optical frame in the pelvis
# frame at zero waist (the waist is locked here), rpy as the pc's cameras.fixed_mount
# builds it: Rz(yaw) Ry(pitch) Rx(roll), pitch positive = nose down.
# Livox MID-360 on torso_link (the pc's lidar_* defaults): 360 deg x -7..52 deg, 10 Hz,
# 200k pts/s -> 360 x 56 = 20160 rays per scan. ponytail: a regular grid, not the
# MID-360's non-repetitive rosette; the relay (ros/mid360.py) adds noise and intensity.
MID360 = dict(body="torso_link", pos=(0.0003, 0.0, 0.416), rpy_deg=(180.0, 2.3, 0.0),
              azimuth_steps=360, elevation_steps=56, elevation_deg=(-7.0, 52.0),
              min_range=0.1, max_range=40.0, hz=10.0)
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
        arm = any(f"_{p}_" in a.target for p in ARM_PARTS)
        kp, kd = gains.get(a.target, (ARM_KP, ARM_KD) if arm else (UPPER_KP, UPPER_KD))
        a.set_to_position(kp=kp, kv=kd)
        a.ctrllimited = mujoco.mjtLimited.mjLIMITED_FALSE  # targets, not torques
    if cfg.get("hands") == "inspire":
        inspire_hands(spec)
    for g in spec.geoms:
        if g.parent != spec.worldbody:
            g.group = ROBOT_GEOM_GROUP
    # the MID-360's frame: the mount the pc assumes (lidar_* defaults), rpy as Rz Ry Rx
    r, pch, y = (math.radians(a) for a in MID360["rpy_deg"])
    rx = np.array([[1, 0, 0], [0, math.cos(r), -math.sin(r)], [0, math.sin(r), math.cos(r)]])
    ry = np.array([[math.cos(pch), 0, math.sin(pch)], [0, 1, 0], [-math.sin(pch), 0, math.cos(pch)]])
    rz = np.array([[math.cos(y), -math.sin(y), 0], [math.sin(y), math.cos(y), 0], [0, 0, 1]])
    quat = np.zeros(4)
    mujoco.mju_mat2Quat(quat, (rz @ ry @ rx).ravel())
    spec.body(MID360["body"]).add_site(name="mid360", pos=MID360["pos"], quat=quat)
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
    for b in cfg.get("bodies", []):
        add_body(spec, b)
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
        elif a.target in ARM_POSE:
            # the arms down too: at 0 the forearms stick forward, and solid Inspire hands hit
            # the pick table on every reset (the robot was shoved 24 cm back, 2026-12-14)
            qpos[m.jnt_qposadr[m.joint(a.target).id]] = ARM_POSE[a.target]
            ctrl[i] = ARM_POSE[a.target]
    spec.add_key(name="stand", qpos=qpos.tolist(), ctrl=ctrl)
    return spec


# The Inspire RH56 hands the real G1 wears, as the pc's pick planner models them (skills/pick/
# arm_geometry.py _HAND_BOXES["inspire"], measured from Unitree's
# g1_29dof_rev_1_0_with_inspire_hand_FTP.urdf, fingers OPEN): boxes (min, max) in the LEFT
# wrist_yaw_link frame; the right hand mirrors y. Unitree's MJCF has rubber hands, and those
# are VISUAL ONLY (contype 0): a palm went through the box (2026-12-14).
# ponytail: open fingers only (the pick never closes them, finger_commands off); the hand's
# mass stays the rubber hand's (in the wrist link's inertia).
INSPIRE_BOXES = {"palm": ((0.0415, -0.0301, -0.0446), (0.2025, 0.0350, 0.0447)),
                 "fingers": ((0.1821, -0.0167, -0.0477), (0.2883, 0.0097, 0.0427)),
                 "thumb": ((0.0954, -0.0531, 0.0203), (0.1691, -0.0119, 0.1213))}
HAND_FRICTION = [1.2, 0.02, 0.002]       # rubbery pads; condim 4, or the box pivots in the grip


def inspire_hands(spec):
    """The rubber hands' meshes -> the Inspire hand as three solid boxes per side."""
    for g in list(spec.geoms):
        if g.meshname.endswith("_rubber_hand"):
            spec.delete(g)
    for side, sy in (("left", 1.0), ("right", -1.0)):
        body = spec.body(f"{side}_wrist_yaw_link")
        for part, (lo, hi) in INSPIRE_BOXES.items():
            lo_, hi_ = list(lo), list(hi)
            if sy < 0:
                lo_[1], hi_[1] = -hi[1], -lo[1]
            body.add_geom(name=f"{side}_inspire_{part}", type=mujoco.mjtGeom.mjGEOM_BOX,
                          pos=[(a + b) / 2 for a, b in zip(lo_, hi_)],
                          size=[(b - a) / 2 for a, b in zip(lo_, hi_)], mass=0, density=0,
                          friction=HAND_FRICTION, condim=4, rgba=[0.25, 0.25, 0.27, 1])


def add_body(spec, b):
    """A free (movable) box from the map's `bodies:`: name, pos (centre, world), size (half
    extents), mass, rgba, friction, optional yaw_deg, `parts` (more solid boxes in the box's
    frame: pos, size, mass, rgba) and `marks`. Marks are black X's drawn
    on one face near its four corners, as on the real pick box (the pc's detector finds the
    box by them, profile red_box_black_x): face (-x/+x/-y/+y, in the box frame), size_m (the
    X's span), stroke_m, inset_m (mark centre to the face's corner, the pc's MARK_INSET_M).
    The marks are visual only: no contact, no mass. Added after the robot's geoms are put in
    group 3, so the camera and the lidar see the box."""
    yaw = math.radians(b.get("yaw_deg", 0.0))
    body = spec.worldbody.add_body(name=b["name"], pos=b["pos"],
                                   quat=[math.cos(yaw / 2), 0, 0, math.sin(yaw / 2)])
    body.add_freejoint(name=f"{b['name']}_free")
    sx, sy, sz = b["size"]
    body.add_geom(name=b["name"], type=mujoco.mjtGeom.mjGEOM_BOX, size=b["size"],
                  mass=b.get("mass", 0.5), rgba=b.get("rgba", [0.85, 0.05, 0.05, 1]),
                  friction=b.get("friction", [0.8, 0.005, 0.0001]), condim=4)
    # extra solid parts in the box's frame (the pick box's handles): pos, size (half), mass
    for i, part in enumerate(b.get("parts", [])):
        body.add_geom(name=f"{b['name']}_part{i}", type=mujoco.mjtGeom.mjGEOM_BOX,
                      pos=part["pos"], size=part["size"], mass=part.get("mass", 0.05),
                      rgba=part.get("rgba", b.get("rgba", [0.85, 0.05, 0.05, 1])),
                      friction=b.get("friction", [0.8, 0.005, 0.0001]), condim=4)
    mk = b.get("marks")
    if not mk:
        return
    face = mk.get("face", "-x")
    axis, sign = "xy".index(face[1]), (1 if face[0] == "+" else -1)
    half, span = (sx, sy)[axis], (sy, sx)[axis]      # normal half depth, the face's half width
    L, w, d = mk.get("size_m", 0.016) * math.sqrt(2) / 2, mk.get("stroke_m", 0.003) / 2, 0.0005
    inset = mk.get("inset_m", 0.01)
    normal = [0.0, 0.0, 0.0]
    normal[axis] = 1.0
    for u in (-1, 1):
        for v in (-1, 1):
            c = [0.0, 0.0, v * (sz - inset)]
            c[axis] = sign * (half + d)
            c[1 - axis] = u * (span - inset)
            for k, ang in enumerate((45.0, -45.0)):
                # a thin bar in the face plane, turned +-45 deg about the face normal
                a = math.radians(ang)
                quat = [math.cos(a / 2)] + [math.sin(a / 2) * x for x in normal]
                size = [0.0, 0.0, L]
                size[axis], size[1 - axis] = d, w
                body.add_geom(name=f"{b['name']}_x{u}{v}{k}", type=mujoco.mjtGeom.mjGEOM_BOX,
                              pos=c, quat=quat, size=size, contype=0, conaffinity=0,
                              mass=0, density=0, rgba=mk.get("rgba", [0.02, 0.02, 0.02, 1]))


def sim_xml(scene_file):
    """The MJCF the sim loads: the scene plus the MID-360 as a MuJoCo engine plugin
    (mujoco_3d_lidar, built in the image). Kept out of the scene itself: Python's
    mujoco cannot load a model naming a plugin it has not registered."""
    c = MID360
    cfg = {"resolution": f"{c['azimuth_steps']} {c['elevation_steps']}",
           "azimuth_range": "-3.141592 3.141592",     # inside [-pi, pi] after rounding
           "elevation_range": " ".join(f"{math.radians(a):.6f}" for a in c["elevation_deg"]),
           "max_range": c["max_range"], "min_range": c["min_range"], "update_rate": c["hz"],
           "async": 1,                               # ray casting off the physics thread
           "geom_group": " ".join(str(g) for g in range(6) if g != ROBOT_GEOM_GROUP)}
    keys = "".join(f'<config key="{k}" value="{v}"/>' for k, v in cfg.items())
    return f"""<mujoco model="g1_sim">
<include file="{scene_file}"/>
<extension><plugin plugin="mujoco.plugin.lidar"><instance name="mid360">{keys}</instance></plugin></extension>
<sensor><plugin name="mid360" instance="mid360" objtype="site" objname="mid360"/></sensor>
</mujoco>
"""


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
    with open(cfg_path, encoding="utf-8") as f:
        spec = build(src, yaml.safe_load(f) or {})
    spec.compile()  # fail the image build, not the sim start, on a bad edit
    with open(out, "w", encoding="utf-8") as f:
        f.write(spec.to_xml())
    sim = out[:-len(".xml")] + "_sim.xml"
    with open(sim, "w", encoding="utf-8") as f:
        f.write(sim_xml(os.path.basename(out)))
    with open(urdf_out, "w", encoding="utf-8") as f:
        f.write(control_urdf(spec, sim))


if __name__ == "__main__":
    main(*sys.argv[1:])

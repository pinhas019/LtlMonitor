#!/usr/bin/env python3
"""The G1's Livox MID-360 for the sim: /livox/lidar (PointCloud2), as the robot's
`lidar` row (tools/g1_livox.sh -> livox_ros_driver2) publishes it.

The installed mujoco_ros2_control ships a 3D-lidar bridge but no MuJoCo engine lidar
for it to read, so this node ray-casts the sim's own scene XML (mj_multiRay), posed
from /odom (the pelvis) and /joint_states (the waist), the robot's geoms excluded (the
pc drops its own body by radius anyway). The scene is the one the sim loaded, read from
its latched /sim/mujoco_model.

Mount (Unitree G1 URDF: mid360_joint on torso_link): xyz (0.0003, 0, 0.416), and the
sensor hangs upside-down, tipped 2.3 deg -- exactly the pc's default knobs
(lidar_roll_deg 180, lidar_pitch_deg 2.3: robot = Rz Ry Rx(roll) . sensor), so the
release's lidar_input.py reads this cloud with no sim overlay.
Sensor (Livox MID-360 spec): FOV 360 x (-7..+52) deg in its own frame, range 0.1-40 m,
range noise 2 cm (1 sigma); 200k pts/s at 10 Hz (MID360_* env to change). Rays are drawn
at random within the FOV each scan: the MID-360's pattern is non-repetitive.
"""
import time
import math
import os

import numpy as np

MOUNT_XYZ = (0.0003, 0.0, 0.416)            # in torso_link
MOUNT_RPY_DEG = (180.0, 2.3, 0.0)           # sensor -> torso, the pc's lidar_* defaults
ROBOT_GROUP = 3                              # make_scene.py puts the robot's geoms here


def rotation(roll_deg, pitch_deg, yaw_deg):
    """Rz(yaw) Ry(pitch) Rx(roll): the pc's lidar_cloud.mount_rotation convention."""
    r, p, y = (math.radians(a) for a in (roll_deg, pitch_deg, yaw_deg))
    rx = np.array([[1, 0, 0], [0, math.cos(r), -math.sin(r)], [0, math.sin(r), math.cos(r)]])
    ry = np.array([[math.cos(p), 0, math.sin(p)], [0, 1, 0], [-math.sin(p), 0, math.cos(p)]])
    rz = np.array([[math.cos(y), -math.sin(y), 0], [math.sin(y), math.cos(y), 0], [0, 0, 1]])
    return rz @ ry @ rx


def directions(n, rng, vmin_deg=-7.0, vmax_deg=52.0):
    """n unit rays in the sensor frame, uniform over the FOV's solid angle."""
    az = rng.uniform(-math.pi, math.pi, n)
    s = rng.uniform(math.sin(math.radians(vmin_deg)), math.sin(math.radians(vmax_deg)), n)
    c = np.sqrt(1 - s * s)
    return np.column_stack([c * np.cos(az), c * np.sin(az), s])


class Mid360:
    def __init__(self, model, points=20000, rmin=0.1, rmax=40.0, noise=0.02, seed=None):
        import mujoco
        self.mj, self.m = mujoco, model
        self.d = mujoco.MjData(model)
        self.torso = model.body("torso_link").id
        self.n, self.rmin, self.rmax, self.noise = points, rmin, rmax, noise
        self.rng = np.random.default_rng(seed)
        self.r_mount = rotation(*MOUNT_RPY_DEG)
        self.groups = np.array([0 if g == ROBOT_GROUP else 1 for g in range(6)], np.uint8)

    def pose(self, qpos):
        """Sensor origin and sensor->world rotation for this robot state."""
        self.d.qpos[:] = qpos
        self.mj.mj_kinematics(self.m, self.d)
        rt = self.d.xmat[self.torso].reshape(3, 3)
        return self.d.xpos[self.torso] + rt @ np.array(MOUNT_XYZ), rt @ self.r_mount

    def scan(self, qpos):
        """[N, 3] float32 hits in the sensor frame (upside-down, as the real driver's)."""
        origin, r_ws = self.pose(qpos)
        dirs = directions(self.n, self.rng)
        vec = np.ascontiguousarray(dirs @ r_ws.T)
        geomid = np.zeros(self.n, np.int32)
        dist = np.zeros(self.n, np.float64)
        self.mj.mj_multiRay(self.m, self.d, origin, vec.ravel(), self.groups, 1, -1,
                            geomid, dist, None, self.n, self.rmax)
        hit = (dist >= self.rmin) & (dist <= self.rmax) & (geomid >= 0)
        rng_m = dist[hit] + self.rng.normal(0, self.noise, int(hit.sum()))
        return (dirs[hit] * rng_m[:, None]).astype(np.float32)


def main():
    import mujoco
    import rclpy
    from nav_msgs.msg import Odometry
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import JointState, PointCloud2, PointField

    from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
    from std_msgs.msg import String

    rclpy.init()
    node = rclpy.create_node("mid360_sim")
    hz = float(os.environ.get("MID360_HZ", "10"))
    pts = int(float(os.environ.get("MID360_PTS_S", "200000")) / hz)
    # the scene the sim actually loaded (ros/sim.launch.py latches it), reloaded when the
    # viewer panel switches maps: never a mismatch
    w = {"xml": None, "lidar": None}
    state = {"stamp": None}

    def load(xml):
        model = mujoco.MjModel.from_xml_path(xml)
        free = next(j for j in range(model.njnt) if model.jnt_type[j] == mujoco.mjtJoint.mjJNT_FREE)
        w.update(xml=xml, lidar=Mid360(model, points=pts), qpos=model.qpos0.copy(),
                 fadr=model.jnt_qposadr[free],
                 jadr={model.joint(j).name: model.joint(j).qposadr[0] for j in range(model.njnt)})
        state["stamp"] = None
        print(f"[mid360] /livox/lidar from {xml}: {pts} pts x {hz:g} Hz, "
              f"mount {MOUNT_XYZ} rpy {MOUNT_RPY_DEG} on torso_link", flush=True)

    latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                         reliability=ReliabilityPolicy.RELIABLE)
    node.create_subscription(String, "/sim/mujoco_model",
                             lambda m: m.data != w["xml"] and load(m.data), latched)

    pub = node.create_publisher(PointCloud2, "/livox/lidar", qos_profile_sensor_data)
    fields = [PointField(name=n, offset=4 * i, datatype=PointField.FLOAT32, count=1)
              for i, n in enumerate(("x", "y", "z", "intensity"))]

    def on_odom(m):
        if w["lidar"] is None:
            return
        p, o = m.pose.pose.position, m.pose.pose.orientation
        w["qpos"][w["fadr"]:w["fadr"] + 7] = (p.x, p.y, p.z, o.w, o.x, o.y, o.z)
        state["stamp"], state["rx"] = m.header.stamp, time.monotonic()

    def on_joints(m):
        if w["lidar"] is None:
            return
        for name, q in zip(m.name, m.position):
            if name in w["jadr"]:
                w["qpos"][w["jadr"][name]] = q

    def tick():
        # No scans while the sim is not running (a map switch restarts it for a few s):
        # the robot is not anywhere then. It also keeps the pc release's lidar_input
        # (1.0.27) alive: a scan without fresh odometry followed by one with it crashes
        # its Accumulator (docs/system.md). ponytail: 0.2 s, i.e. ~90 missed /odom msgs.
        if state["stamp"] is None or time.monotonic() - state["rx"] > 0.2:
            return
        xyz = w["lidar"].scan(w["qpos"])
        data = np.column_stack([xyz, np.full(len(xyz), 100.0, np.float32)]).astype(np.float32)
        msg = PointCloud2(height=1, width=len(data), fields=fields, is_bigendian=False,
                          point_step=16, row_step=16 * len(data), is_dense=True,
                          data=data.tobytes())
        msg.header.stamp, msg.header.frame_id = state["stamp"], "livox_frame"
        pub.publish(msg)

    node.create_subscription(Odometry, "/odom", on_odom, 10)
    node.create_subscription(JointState, "/joint_states", on_joints, 10)
    node.create_timer(1.0 / hz, tick)
    rclpy.spin(node)


if __name__ == "__main__":
    main()

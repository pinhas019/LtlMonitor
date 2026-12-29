#!/usr/bin/env python3
"""The G1's Livox MID-360 driver, in the sim: the console's "lidar" row.

The scans come from MuJoCo itself. The sim loads the scene with a mujoco_3d_lidar engine
plugin (mujoco.plugin.lidar) on a `mid360` site at the real mount (make_scene.py: torso_link,
xyz (0.0003, 0, 0.416), rpy (180, 2.3, 0), the pc's lidar_* defaults); it ray-casts inside
the physics against the scene (robot geoms excluded), and mujoco_ros2_control's
Mujoco3dLidarPlugin publishes the raw rays on /sim/livox/points (livox_frame, x y z, NaN =
no return). This row is the driver on top, so starting/stopping it starts/stops
/livox/lidar as on the robot, and it makes the cloud look like the real driver's:
  * no-returns dropped (the real driver sends none),
  * range noise along each ray (NOISE_M, 1 sigma; the Livox spec is ~2 cm),
  * an intensity field (the real driver has one; constant here),
  * no scans while /odom is stale (STALE_S): the sim is restarting (a map switch) and the
    robot is nowhere. This also keeps the pc release's lidar_input alive: an odometry gap
    crashed its accumulator (awesome-humanoid-pc PR #72).
"""
import os
import time

import numpy as np

NOISE_M = float(os.environ.get("MID360_NOISE_M", "0.02"))
STALE_S = 0.2
INTENSITY = 100.0


def driver_points(xyz, rng, noise=NOISE_M):
    """Raw plugin rays [N,3] (NaN = no return) -> [M,4] x y z intensity, noisy range."""
    xyz = np.asarray(xyz, np.float64)
    xyz = xyz[np.isfinite(xyz).all(axis=1)]
    r = np.linalg.norm(xyz, axis=1)
    xyz, r = xyz[r > 0], r[r > 0]
    scale = (r + rng.normal(0.0, noise, len(r))) / r
    out = np.empty((len(xyz), 4), np.float32)
    out[:, :3] = xyz * scale[:, None]
    out[:, 3] = INTENSITY
    return out


def fresh(now, last_odom, stale=STALE_S):
    return last_odom is not None and now - last_odom <= stale


def main():
    import rclpy
    from nav_msgs.msg import Odometry
    from rclpy.qos import QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
    from sensor_msgs.msg import PointCloud2, PointField
    from sensor_msgs_py import point_cloud2 as pc2

    rclpy.init()
    node = rclpy.create_node("mid360_driver_sim")
    rng = np.random.default_rng()
    odom = {"t": None}
    pub = node.create_publisher(PointCloud2, "/livox/lidar", qos_profile_sensor_data)
    fields = [PointField(name=n, offset=4 * i, datatype=PointField.FLOAT32, count=1)
              for i, n in enumerate(("x", "y", "z", "intensity"))]

    def on_scan(m):
        if not fresh(time.monotonic(), odom["t"]):
            return
        pts = driver_points(pc2.read_points_numpy(m, field_names=("x", "y", "z")), rng)
        out = PointCloud2(height=1, width=len(pts), fields=fields, is_bigendian=False,
                          point_step=16, row_step=16 * len(pts), is_dense=True,
                          data=pts.tobytes())
        out.header = m.header                    # the sim's stamp, livox_frame
        pub.publish(out)

    # best effort, newest only: a reliable depth-1 reader of the 450 Hz /odom gets ~2 Hz
    node.create_subscription(Odometry, "/odom", lambda m: odom.__setitem__("t", time.monotonic()),
                             QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT))
    node.create_subscription(PointCloud2, "/sim/livox/points", on_scan, qos_profile_sensor_data)
    print(f"[mid360] /livox/lidar from the MuJoCo lidar plugin (/sim/livox/points), "
          f"noise {NOISE_M} m", flush=True)
    rclpy.spin(node)


if __name__ == "__main__":
    main()

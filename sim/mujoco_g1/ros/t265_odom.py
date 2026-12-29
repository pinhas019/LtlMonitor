#!/usr/bin/env python3
"""The G1's T265 tracking camera, played from the sim's ground-truth odom.

  /odom (mujoco_ros2_control free joint, perfect)  ->  /t265/odom/sample (as the real
  realsense driver names it: frame t265_odom_frame, child t265_pose_frame, 200 Hz)

The real navigator reads /t265/odom/sample (config pc/path_manager.yaml odom_topic), and
the T265 is not perfect: visual-inertial odometry drifts with distance and turns. Errors
added here: a distance scale error, a heading random walk, white noise on the output.
It starts at (0, 0, 0) where the sim starts, as the driver does at its own start.
ponytail: a drift model, not a VIO; tune T265_* env if the real drift is measured.
"""
import math
import os
import random


class DriftOdom:
    """True planar pose in -> T265-like pose out. Errors integrate per step."""

    def __init__(self, scale_err=0.01, yaw_rw=0.003, pos_noise=0.003, rng=random.Random(0)):
        self.scale_err, self.yaw_rw, self.pos_noise, self.rng = scale_err, yaw_rw, pos_noise, rng
        self.prev = None
        self.x = self.y = 0.0
        self.yaw_err = 0.0

    def step(self, x, y, yaw, dt):
        if self.prev is None:
            self.prev, self.x, self.y = (x, y), x, y
        dx, dy = x - self.prev[0], y - self.prev[1]
        self.prev = (x, y)
        self.yaw_err += self.rng.gauss(0.0, self.yaw_rw * math.sqrt(max(dt, 0.0)))
        c, s, k = math.cos(self.yaw_err), math.sin(self.yaw_err), 1.0 + self.scale_err
        self.x += k * (c * dx - s * dy)
        self.y += k * (s * dx + c * dy)
        n = self.rng.gauss
        return (self.x + n(0.0, self.pos_noise), self.y + n(0.0, self.pos_noise),
                yaw + self.yaw_err)


def main():
    import rclpy
    from nav_msgs.msg import Odometry

    env = os.environ
    drift = DriftOdom(float(env.get("T265_SCALE_ERR", 0.01)), float(env.get("T265_YAW_RW", 0.003)),
                      float(env.get("T265_POS_NOISE", 0.003)),
                      random.Random(int(env.get("T265_SEED", 0))))
    rclpy.init()
    node = rclpy.create_node("t265_sim")
    pub = node.create_publisher(Odometry, "/t265/odom/sample", 10)
    last = {"t": None, "pub": 0.0}

    def on_odom(m):
        t = m.header.stamp.sec + m.header.stamp.nanosec * 1e-9
        dt = 0.0 if last["t"] is None else t - last["t"]
        last["t"] = t
        q = m.pose.pose.orientation
        yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        x, y, _ = drift.step(m.pose.pose.position.x, m.pose.pose.position.y, yaw, dt)
        if t - last["pub"] < 0.005:  # 200 Hz, as the T265
            return
        last["pub"] = t
        # Roll/pitch kept from the truth (the T265's IMU sees gravity), yaw rotated by the error.
        e = drift.yaw_err
        cz, sz = math.cos(e / 2), math.sin(e / 2)
        out = Odometry()
        out.header.stamp, out.header.frame_id, out.child_frame_id = (
            m.header.stamp, "t265_odom_frame", "t265_pose_frame")
        out.pose.pose.position.x, out.pose.pose.position.y = x, y
        out.pose.pose.position.z = m.pose.pose.position.z
        o = out.pose.pose.orientation  # q_err(z) * q
        o.w = cz * q.w - sz * q.z
        o.x = cz * q.x - sz * q.y
        o.y = cz * q.y + sz * q.x
        o.z = cz * q.z + sz * q.w
        # /odom's linear twist is world-frame (measured 2026-12-13: at 85 deg yaw it matched
        # d(position)/dt), angular body-frame. Passed through; the real T265 driver's twist
        # frame is not checked here.
        out.twist = m.twist
        pub.publish(out)

    node.create_subscription(Odometry, "/odom", on_odom, 50)
    rclpy.spin(node)


if __name__ == "__main__":
    main()

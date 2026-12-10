#!/usr/bin/env python3
"""The sim camera, republished under the names the real robot and the pc app use, so the
nav GUI's camera panels and AR overlay work unchanged:

  /sim/camera/color (rgb8)    -> /camera/color/image_raw, /depth_anything/color_image
  /sim/camera/camera_info     -> /camera/color/camera_info
  /sim/camera/depth (32FC1 m) -> /camera/aligned_depth_to_color/image_raw (16UC1 mm, as the
                                 RealSense), /depth_anything/depth_colormap (rgb8, jet 0-MAX_M)

The sim renders color and depth from one camera, so depth is aligned to color already.
    python3 camera_feeds.py [--selftest]
"""
import sys

import numpy as np

MAX_M = 5.0   # colormap range, like the pc's depth panel


def jet(depth_m, max_m=MAX_M):
    """(H,W) float metres -> (H,W,3) uint8 jet; near = red, far = blue, invalid = black."""
    t = np.clip(1.0 - np.nan_to_num(depth_m, nan=0.0) / max_m, 0.0, 1.0)
    rgb = np.stack([np.clip(1.5 - abs(4 * t - k), 0, 1) for k in (3, 2, 1)], axis=-1)
    rgb[~(np.isfinite(depth_m) & (depth_m > 0))] = 0
    return (rgb * 255).astype(np.uint8)


def to_mm(depth_m):
    """(H,W) float metres -> uint16 mm, 0 = invalid (RealSense convention)."""
    d = np.nan_to_num(depth_m, nan=0.0, posinf=0.0)
    return np.clip(d * 1000.0, 0, 65535).astype(np.uint16)


def main():
    import rclpy
    from sensor_msgs.msg import CameraInfo, Image

    rclpy.init()
    node = rclpy.create_node("sim_camera_feeds")
    pub = {t: node.create_publisher(Image, t, 2) for t in (
        "/camera/color/image_raw", "/depth_anything/color_image",
        "/camera/aligned_depth_to_color/image_raw", "/depth_anything/depth_colormap")}

    def image(src, encoding, arr):
        return Image(header=src.header, height=arr.shape[0], width=arr.shape[1],
                     encoding=encoding, step=arr.strides[0], data=arr.tobytes())

    def on_color(m):
        pub["/camera/color/image_raw"].publish(m)
        pub["/depth_anything/color_image"].publish(m)

    def on_depth(m):
        d = np.frombuffer(bytes(m.data), np.float32).reshape(m.height, m.step // 4)[:, :m.width]
        pub["/camera/aligned_depth_to_color/image_raw"].publish(image(m, "16UC1", to_mm(d)))
        pub["/depth_anything/depth_colormap"].publish(image(m, "rgb8", jet(d)))

    info = node.create_publisher(CameraInfo, "/camera/color/camera_info", 2)
    node.create_subscription(CameraInfo, "/sim/camera/camera_info", info.publish, 2)
    node.create_subscription(Image, "/sim/camera/color", on_color, 2)
    node.create_subscription(Image, "/sim/camera/depth", on_depth, 2)
    rclpy.spin(node)


def selftest():
    d = np.array([[0.0, 0.5, MAX_M, np.nan, np.inf]], np.float32)
    c = jet(d)
    assert c.shape == (1, 5, 3) and c.dtype == np.uint8
    assert (c[0, 0] == 0).all() and (c[0, 3] == 0).all() and (c[0, 4] == 0).all()  # invalid black
    assert c[0, 1, 0] > c[0, 1, 2] and c[0, 2, 2] > c[0, 2, 0]       # near red, far blue
    assert to_mm(d).tolist() == [[0, 500, 5000, 0, 0]]
    print("camera_feeds selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()

"""Pinhole RGB-D camera."""
import math
import os

from ..geometry import MOUNT_TO_USD_CAMERA, quat_mul
from .base import SENSORS, Sensor

FOCAL_MM = 24.0  # arbitrary: only aperture / focal matters


@SENSORS.register("rgbd_camera")
class RgbdCamera(Sensor):
    def __init__(self, *, width, height, vfov_deg, clip_m, window, **base):
        super().__init__(**base)
        self.width, self.height, self.vfov_deg = width, height, vfov_deg
        self.clip_m, self.window = clip_m, window
        self.sensor = None

    def attach(self, stage, mount):
        from isaacsim.core.experimental.prims import XformPrim
        from isaacsim.sensors.experimental.rtx import CameraSensor, RtxCamera
        from pxr import Gf, UsdGeom

        path = f"{mount.parent}/{self.name}"
        camera = RtxCamera(path)
        XformPrim(path, reset_xform_op_properties=True).set_local_poses(
            translations=[mount.pos], orientations=[quat_mul(mount.quat, MOUNT_TO_USD_CAMERA)])
        usd = UsdGeom.Camera(stage.GetPrimAtPath(path))
        aperture = 2.0 * FOCAL_MM * math.tan(math.radians(self.vfov_deg) / 2.0)
        usd.CreateFocalLengthAttr(FOCAL_MM)
        usd.CreateVerticalApertureAttr(aperture)
        usd.CreateHorizontalApertureAttr(aperture * self.width / self.height)
        usd.CreateClippingRangeAttr(Gf.Vec2f(*self.clip_m))
        self.sensor = CameraSensor(camera, resolution=(self.height, self.width),
                                   annotators=["rgb", "distance_to_image_plane"])
        if self.window:
            from omni.kit.viewport.utility import create_viewport_window
            create_viewport_window(self.name, camera_path=path, **self.window)

    def check(self, out_dir):
        import numpy as np
        from PIL import Image

        rgb, depth = (self.sensor.get_data(a)[0] for a in ("rgb", "distance_to_image_plane"))
        if rgb is None or depth is None:
            return False, "no data"
        rgb, depth = rgb.numpy()[..., :3], depth.numpy()
        Image.fromarray(rgb).save(os.path.join(out_dir, f"{self.name}.png"))
        seen = depth[np.isfinite(depth)]
        ok = bool(rgb.std() > 1.0 and seen.size)
        span = f"{seen.min():.2f}..{seen.max():.2f} m" if seen.size else "none"
        return ok, f"rgb {rgb.shape} std {rgb.std():.1f}, depth {span}"

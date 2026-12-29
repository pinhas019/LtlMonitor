"""The world around the robot: floor, lights, obstacles, start pose."""
from abc import ABC, abstractmethod

import yaml

from .registry import Registry

ENVS = Registry()


class Env(ABC):
    start = (0.0, 0.0, 0.0)  # x, y, yaw_deg

    @abstractmethod
    def build(self, stage):
        """Add the world to an empty stage."""


@ENVS.register("map")
class MapEnv(Env):
    """A maps/*.yaml of the MuJoCo sim: `size` is half extents, or [radius, half height]."""

    def __init__(self, *, map, start, dome_light, sun_light):
        self.map, self.start = map, tuple(start)
        self.dome_light, self.sun_light = dome_light, sun_light

    def build(self, stage):
        from isaacsim.core.experimental.objects import DistantLight, DomeLight, GroundPlane

        GroundPlane("/World/GroundPlane", positions=[0.0, 0.0, 0.0])
        DomeLight("/World/DomeLight").set_intensities(self.dome_light)
        DistantLight("/World/DistantLight").set_intensities(self.sun_light)
        with open(self.map, encoding="utf-8") as f:
            world = yaml.safe_load(f) or {}
        # ponytail: static obstacles only; add free bodies and hands with the pick scene.
        skipped = sorted(set(world) - {"obstacles"})
        if skipped:
            print(f"[env] {self.map}: not built in Isaac yet: {skipped}", flush=True)
        for ob in world.get("obstacles", []):
            self._obstacle(stage, ob)

    @staticmethod
    def _obstacle(stage, ob):
        from pxr import Gf, UsdGeom, UsdPhysics

        path, size = f"/World/Map/{ob['name']}", ob["size"]
        kind = ob.get("type", "box")
        if kind == "box":
            shape, scale = UsdGeom.Cube.Define(stage, path), size
            shape.CreateSizeAttr(2.0)
        elif kind == "cylinder":
            shape, scale = UsdGeom.Cylinder.Define(stage, path), (1.0, 1.0, 1.0)
            shape.CreateRadiusAttr(size[0])
            shape.CreateHeightAttr(2.0 * size[1])
            shape.CreateAxisAttr("Z")
        else:
            raise ValueError(f"obstacle {ob['name']}: unknown type {kind!r}")
        shape.AddTranslateOp().Set(Gf.Vec3d(*ob["pos"]))
        shape.AddRotateZOp().Set(float(ob.get("yaw_deg", 0.0)))
        shape.AddScaleOp().Set(Gf.Vec3f(*scale))
        shape.CreateDisplayColorAttr([Gf.Vec3f(*ob.get("rgba", (0.8, 0.4, 0.2, 1))[:3])])
        UsdPhysics.CollisionAPI.Apply(shape.GetPrim())

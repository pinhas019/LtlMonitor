"""The robot model. Knows links and mounts; knows nothing about which sensors use them."""
from abc import ABC, abstractmethod

from .geometry import Mount, quat_from_rpy
from .registry import Registry

ROBOTS = Registry()


class Robot(ABC):
    @abstractmethod
    def spawn(self, stage, start):
        """Add the robot at start = (x, y, yaw_deg)."""

    @abstractmethod
    def mount(self, name) -> Mount:
        """The named mount point. After spawn()."""

    @abstractmethod
    def base_height(self) -> float:
        """Base link height above the world origin, metres."""


@ROBOTS.register("usd")
class UsdRobot(Robot):
    def __init__(self, *, usd, spawn_height, base_link, pin_base, mounts, prim="/World/Robot"):
        self.usd, self.spawn_height, self.base_link = usd, spawn_height, base_link
        self.pin_base, self.mounts, self.prim = pin_base, mounts, prim
        self.stage = None

    def spawn(self, stage, start):
        import isaacsim.core.experimental.utils.stage as stage_utils
        from isaacsim.core.experimental.prims import XformPrim

        self.stage = stage
        usd = self.usd
        if usd.startswith("isaac:/"):  # NVIDIA's asset tree
            from isaacsim.storage.native import get_assets_root_path
            usd = get_assets_root_path() + usd[len("isaac:/"):]
        stage_utils.add_reference_to_stage(usd_path=usd, path=self.prim)
        x, y, yaw = start
        XformPrim(self.prim, positions=[[x, y, self.spawn_height]],
                  orientations=[quat_from_rpy((0, 0, yaw))], reset_xform_op_properties=True)
        if self.pin_base:
            self._pin()

    def _link(self, name):
        from pxr import Usd, UsdPhysics

        links = {p.GetName(): p for p in Usd.PrimRange(self.stage.GetPrimAtPath(self.prim))
                 if p.HasAPI(UsdPhysics.RigidBodyAPI)}
        if name not in links:
            raise KeyError(f"no link {name!r} in {self.usd}; links: {sorted(links)}")
        return links[name]

    def _world(self, link):
        from pxr import UsdGeom
        return UsdGeom.XformCache().GetLocalToWorldTransform(self._link(link)).RemoveScaleShear()

    def _pin(self):
        from pxr import Gf, UsdPhysics

        world = self._world(self.base_link)
        joint = UsdPhysics.FixedJoint.Define(self.stage, "/World/base_pin")
        joint.CreateBody1Rel().SetTargets([self._link(self.base_link).GetPath()])
        joint.CreateLocalPos0Attr(Gf.Vec3f(world.ExtractTranslation()))
        joint.CreateLocalRot0Attr(Gf.Quatf(world.ExtractRotationQuat()))

    def mount(self, name):
        from pxr import Gf

        m = self.mounts[name]
        w, x, y, z = quat_from_rpy(m["rpy_deg"])
        pose = Gf.Matrix4d().SetRotate(Gf.Quatd(w, x, y, z))
        pose.SetTranslateOnly(Gf.Vec3d(*m["pos"]))
        # Calibrated in one link's frame, attached to another. Gf uses row vectors.
        pose = pose * self._world(m.get("measured_in", m["link"])) * self._world(m["link"]).GetInverse()
        q = pose.ExtractRotationQuat()
        return Mount(str(self._link(m["link"]).GetPath()), tuple(pose.ExtractTranslation()),
                     (q.GetReal(), *q.GetImaginary()))

    def base_height(self):
        return self._world(self.base_link).ExtractTranslation()[2]

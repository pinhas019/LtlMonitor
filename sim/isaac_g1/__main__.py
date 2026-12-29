"""Composition root: the only file that knows every part.

    python -m isaac_g1 [--app NAME] [--set key=value ...] [--check DIR]
"""
import argparse
import json
import os
import sys

from . import config
from .stream import WebRtcStream


def main():
    ap = argparse.ArgumentParser(prog="isaac_g1")
    ap.add_argument("--app", default="default", help="configs/app/<name>.yaml")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                    help="robot=h1 swaps a part, stream.signal_port=49200 sets one value")
    ap.add_argument("--check", metavar="DIR", help="check every sensor, write DIR/result.json, exit")
    args = ap.parse_args()

    cfg = config.load(args.app, args.set)
    sim, view = cfg["sim"], cfg["view"]
    stream = WebRtcStream(**cfg["stream"])
    sys.argv = [sys.argv[0], *stream.kit_args()]  # SimulationApp passes the rest to Kit

    from isaacsim import SimulationApp

    width, height = view["size"]  # window = stream size, or the stream server floods the log
    app = SimulationApp(
        launch_config={"headless": True, "hide_ui": False, "renderer": sim["renderer"],
                       "width": width, "height": height,
                       "window_width": width, "window_height": height},
        experience=os.path.join(os.environ["ISAAC_PATH"], "apps", sim["experience"]))
    try:
        run(app, cfg, stream, args.check)
    except BaseException:
        import traceback
        traceback.print_exc()  # close() may end the process before Python prints it
        raise
    finally:
        app.close()


def run(app, cfg, stream, check_dir):
    import isaacsim.core.experimental.utils.stage as stage_utils
    import omni.timeline
    from isaacsim.core.simulation_manager import SimulationManager

    from .env import ENVS
    from .robot import ROBOTS
    from .sensors import SENSORS

    env = ENVS.build(cfg["env"])
    robot = ROBOTS.build(cfg["robot"])
    sensors = [SENSORS.build(c, name=name) for name, c in cfg["sensors"].items()]

    SimulationManager.set_physics_sim_device(cfg["sim"]["physics_device"])
    SimulationManager.set_physics_dt(1.0 / cfg["sim"]["physics_hz"])
    stage_utils.create_new_stage()
    stage_utils.define_prim("/World", "Xform")
    stage_utils.define_prim("/World/PhysicsScene", "PhysicsScene")
    stage = stage_utils.get_current_stage(backend="usd")

    env.build(stage)
    robot.spawn(stage, env.start)
    while stage_utils.is_stage_loading():
        app.update()
    for sensor in sensors:
        sensor.attach(stage, robot.mount(sensor.mount))
    set_view(stage, cfg["view"])

    omni.timeline.get_timeline_interface().play()
    print(f"[app] streaming on {stream}", flush=True)
    frame = 0
    while app.is_running():
        app.update()
        frame += 1
        if check_dir and frame == cfg["sim"]["check_after_frames"]:
            check(app, robot, sensors, check_dir)
            return


def set_view(stage, view):
    from omni.kit.viewport.utility import get_active_viewport
    from pxr import Gf, UsdGeom

    camera = UsdGeom.Camera.Define(stage, "/World/ViewCamera")
    camera.CreateFocalLengthAttr(view["focal_mm"])
    camera.AddTransformOp().Set(Gf.Matrix4d().SetLookAt(
        Gf.Vec3d(*view["eye"]), Gf.Vec3d(*view["target"]), Gf.Vec3d(0, 0, 1)).GetInverse())
    get_active_viewport().camera_path = "/World/ViewCamera"


def check(app, robot, sensors, out_dir):
    from omni.kit.viewport.utility import capture_viewport_to_file, get_active_viewport

    os.makedirs(out_dir, exist_ok=True)
    results = {s.name: s.check(out_dir) for s in sensors}
    capture_viewport_to_file(get_active_viewport(), os.path.join(out_dir, "viewport.png"))
    for _ in range(60):  # the capture is written a few frames later
        app.update()
    summary = {"ok": all(ok for ok, _ in results.values()), "base_height_m": robot.base_height(),
               "sensors": {name: {"ok": ok, "detail": detail} for name, (ok, detail) in results.items()}}
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(f"[check] {json.dumps(summary)}", flush=True)


if __name__ == "__main__":
    main()

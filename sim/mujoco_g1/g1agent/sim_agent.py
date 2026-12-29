#!/usr/bin/env python3
"""The G1's agent for the sim: the robot release's own agent code, run in a `sim` mode.

The live robot/agent (mounted :ro at $ROBOT_REPO) serves the pc console exactly as on
the robot: TLS WSS, the token, every route, the Supervisor, the lifecycle. Only what
would touch hardware the sim does not have is swapped, the way the release's own
sandbox mode swaps it (agent/modes.py):

  services   loco, watchdog: the release's commands (agent/services.py) with the sim's
             local.yaml (iface lo, ROS setup of this image): the live loco_server.py and
             agx_watchdog.py, unchanged. bridge: the sim's T265 model (ros/t265_odom.py)
             publishes /t265/odom/sample, which is the bridge's output on the robot (the
             sim has no Unitree /odommodestate to bridge). lidar: the sim's MID-360
             (ros/mid360.py) publishes /livox/lidar, the driver's output. arm: the
             release's arm_server.py, unchanged, on loopback DDS; the sim answers its
             rt/lowstate and rt/arm_sdk (policy_node, arm_sdk.py). utlidar (the vendor
             stream), slam (FAST-LIO), rf_pub: refused, not in the sim.
  lifecycle  up/down without tools/g1_trav.sh (it sweeps every trav_* container and the
             RF services of its host: this pc's).
  cameras    NoCameras: the sim's head camera is always on, like the robot's drivers.
  linkd      NoLinkd/NoClient.
  routes     all, except RF writes, clock set, camera restart and hands (409). FSM, speed
             and E-STOP act on the sim through the Unitree loco service on loopback DDS.
"""
import os
import sys

REPO = os.environ.get("ROBOT_REPO", "/awesome-humanoid/robot")
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "lib"))

SIM_REFUSED = {
    ("POST", "/v1/clock"): "the sim shares this pc's clock",
    ("POST", "/v1/robot/camera_restart"): "the sim's head camera is always on",
    ("GET", "/v1/robot/hand"): "the sim G1 has no hands",
    ("POST", "/v1/robot/hand"): "the sim G1 has no hands",
}
NOT_IN_SIM = ("utlidar", "slam", "rf_pub")
T265 = os.environ.get("SIM_T265", "/app/ros/t265_odom.py")
MID360 = os.environ.get("SIM_MID360", "/app/ros/mid360.py")


def sim_specs(specs, Spec):
    """The release's specs -> the sim's: loco/watchdog/arm kept, bridge = the T265 model."""
    out = dict(specs)
    out["bridge"] = Spec(lambda net, dry: f"exec python3 -u {T265}", [])
    out["lidar"] = Spec(lambda net, dry: f"exec python3 -u {MID360}", [])
    for name in NOT_IN_SIM:
        if name in out:
            out[name] = Spec(lambda net, dry, n=name: f"echo 'sim: the sim G1 has no {n}' >&2; exit 1", [])
    return out


def sim_routes(routes, ApiError):
    def refuse(key, why):
        def fn(body, q):
            raise ApiError(409, f"sim: {key[0]} {key[1]}: {why}")
        return fn
    out = {}
    for key, fn in routes.items():
        if key in SIM_REFUSED:
            out[key] = refuse(key, SIM_REFUSED[key])
        elif key[1].startswith("/v1/rf/") and key[0] == "POST":
            out[key] = refuse(key, "the sim has no RF mesh")
        else:
            out[key] = fn
    return out


def make_mode():
    from agent.cameras import NoCameras
    from agent.linkd import NoClient, NoLinkd
    from agent.modes import AgentMode
    from agent.supervisor import Spec, Supervisor
    from agent.wss import ApiError

    class SimMode(AgentMode):
        name = "sim"

        def check(self, cfg, release_cfg):
            g1 = cfg["hosts"]["g1"]["links"]
            bad = [n for n, link in g1.items() if link.get("addr") not in ("127.0.0.1", "localhost")]
            if bad:
                raise ValueError(f"sim agent: hosts.g1.links {bad} are not loopback: refusing to run")

        def supervisor(self, specs, settle_s, grace_s, keep):
            return Supervisor(sim_specs(specs, Spec), settle_s, grace_s, keep)

        def run_action(self, live_action):
            return lambda verb: (True, f"sim: tools/g1_trav.sh {verb} not run (it sweeps this pc)")

        def cameras(self, live):
            return NoCameras()

        def linkd(self, live, client):
            return NoLinkd(), NoClient()

        def routes(self, routes):
            return sim_routes(routes, ApiError)

    return SimMode()


def main():
    import threading

    import config_loader as C
    from agent import wss
    from agent.agent import Agent

    cfg = C.load()
    token = ((cfg["robot"].get("agent") or {}).get("token") or "").strip()
    if len(token) < 16:
        sys.exit("sim agent: no token (local.yaml robot.agent.token)")
    mode = make_mode()
    try:
        mode.check(cfg, None)
    except ValueError as e:
        sys.exit(str(e))
    os.chdir(REPO)  # the services' commands are relative to the robot repo, as on the robot
    agent = Agent(cfg, mode=mode)
    threading.Thread(target=agent.deadline_loop, daemon=True).start()
    tls = os.path.join(C.local_dir(), "tls")
    wss.serve("127.0.0.1", C.port(cfg, "g1_agent"), os.path.join(tls, "agent.crt"),
              os.path.join(tls, "agent.key"), wss.Dispatcher(agent.routes(), token),
              log=lambda m: print(f"[agent sim] {m}", flush=True))


if __name__ == "__main__":
    main()

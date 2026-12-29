#!/usr/bin/env python3
"""Navigator end-to-end check (compose overlay docker-compose.nav.yml). Exit 0 = PASS.

awesome-humanoid's path_manager drives the sim G1 round a circle of waypoints, planning
on the sim camera's depth cloud (traversability_source "raw"). Nothing here sends a
velocity or publishes a status: the navigator does both, and the monitor reads the real
/path_manager/status.

  1. live:   a verdict with no stale sources (status included), fell_over ACCEPTED
  2. circle: LAPS laps of radius RADIUS m, left of the start, CCW. PASS needs the
             navigator's status `finished`, cumulative yaw >= 0.9 * LAPS * 360 deg, the
             pelvis above 0.5 m throughout, and fell_over ACCEPTED in every verdict
"""
import json
import math
import os
import signal
import sys
import threading
import time

import rclpy
from nav_msgs.msg import Odometry
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import fm, wait_for  # noqa: E402
from skill_monitor.core.api import VERDICT  # noqa: E402

RADIUS = float(os.environ.get("NAV_RADIUS", "1.5"))
LAPS = int(os.environ.get("NAV_LAPS", "2"))
STEPS = 8  # waypoints per lap
TIMEOUT_S = 60.0 * LAPS


def circle(radius=RADIUS, laps=LAPS, steps=STEPS):
    """path_manager's set_waypoints payload: index 0 is the locked origin, then a CCW circle
    through it with centre (0, radius) in the start frame (+x forward, +y left). Every
    waypoint has its own id, so lap 2 is not 'already passed'."""
    wps = [{"id": 0, "x": 0.0, "y": 0.0}]
    for k in range(1, laps * steps + 1):
        a = 2 * math.pi * k / steps
        wps.append({"id": k, "x": round(radius * math.sin(a), 3),
                    "y": round(radius - radius * math.cos(a), 3)})
    return wps


def yaw(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))


def main():
    rclpy.init()
    node = rclpy.create_node("g1_nav_check")
    verdicts, status, st = [], {}, {"turned": 0.0, "zmin": 9.9, "yaw": None}
    node.create_subscription(String, VERDICT,
                             lambda m: verdicts.append(json.loads(m.data)), 10)
    node.create_subscription(String, "/path_manager/status",
                             lambda m: status.update(json.loads(m.data)), 10)

    def on_odom(m):
        y, z = yaw(m.pose.pose.orientation), m.pose.pose.position.z
        if st["yaw"] is not None:
            st["turned"] += math.atan2(math.sin(y - st["yaw"]), math.cos(y - st["yaw"]))
        st.update(yaw=y, z=z, zmin=min(st["zmin"], z))
    node.create_subscription(Odometry, "/odom", on_odom, 10)
    latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                         durability=DurabilityPolicy.TRANSIENT_LOCAL)
    wps_pub = node.create_publisher(String, "/path_manager/set_waypoints", latched)
    origin_pub = node.create_publisher(String, "/path_manager/reset_odom_origin", 10)
    stop = threading.Event()

    def spin():
        while not stop.is_set():
            rclpy.spin_once(node, timeout_sec=0.05)
    threading.Thread(target=spin, daemon=True).start()

    try:
        live = wait_for(lambda: next((v for v in reversed(verdicts)
                                      if not v["risk"]["stale_sources"]), None), 120,
                        "a verdict with no stale sources (navigator status included)")
        assert fm(live, "fell_over") == "ACCEPTED", live
        wait_for(lambda: st["yaw"] is not None or None, 10, "/odom")
        print(f"1. live: phase={live['phase']} verdict={live['verdict']} "
              f"nav={status.get('mode')}/{status.get('state')}")

        origin_pub.publish(String(data="sim"))  # the circle starts where the robot stands now
        time.sleep(1.0)
        n0, t0 = len(verdicts), time.monotonic()
        st.update(turned=0.0, zmin=st["z"])
        wps_pub.publish(String(data=json.dumps(circle())))
        wait_for(lambda: status.get("finished") is False or None, 15, "the navigator to start")
        wait_for(lambda: status.get("finished") or st["zmin"] < 0.5 or None,
                 TIMEOUT_S, f"{LAPS} laps")
        during = verdicts[n0:]
        laps = abs(st["turned"]) / (2 * math.pi)
        last = during[-1] if during else {}
        print(f"2. circle r={RADIUS} m: {laps:.2f} laps in {time.monotonic() - t0:.0f} s, "
              f"pelvis z min {st['zmin']:.2f}, nav state={status.get('state')}, "
              f"{len(during)} verdicts, last phase={last.get('phase')} verdict={last.get('verdict')}")
        assert st["zmin"] > 0.5, "fell while navigating"
        assert laps >= 0.9 * LAPS, f"turned only {laps:.2f} laps"
        bad = [v for v in during if fm(v, "fell_over") != "ACCEPTED"]
        assert during and not bad, f"fell_over fired while walking upright: {bad[:1]}"
        print("PASS")
        return 0
    except Exception as e:  # noqa: BLE001  any failure is a FAIL line + exit 1
        print(f"FAIL: {type(e).__name__}: {e}")
        return 1
    finally:
        stop.set()


def _hung(*_):
    print("FAIL: nav check exceeded its time limit (DDS hang?)", flush=True)
    os._exit(2)


if __name__ == "__main__":
    assert circle(1.0, 1, 4)[1:] == [{"id": 1, "x": 1.0, "y": 1.0}, {"id": 2, "x": 0.0, "y": 2.0},
                                     {"id": 3, "x": -1.0, "y": 1.0}, {"id": 4, "x": -0.0, "y": 0.0}]
    signal.signal(signal.SIGALRM, _hung)
    signal.alarm(int(180 + TIMEOUT_S))
    code = main()
    sys.stdout.flush()
    os._exit(code)  # skip rclpy teardown under the spin thread

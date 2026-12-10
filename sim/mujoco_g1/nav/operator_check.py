#!/usr/bin/env python3
"""The operator chain, scripted (docker-compose.operator.yml, profile `check`). Exit 0 = PASS.

Sends what the two GUIs send, through the same transports, so the chain is checked
without clicking:
  1. MANUAL: g1_console's packets (network_layer.encode_cmd, UDP 127.0.0.1:8898) drive
     control_layer -> /cmd_vel -> movement_layer -> loco_server: >= 0.5 m forward
  2. AUTO:   the nav GUI's /path_manager/set_waypoints (two waypoints) + the console's
     AUTO packet: path_manager plans on the camera cloud and reaches both, ending within
     END_TOL_M of the last one (its own map frame) on a path <= PATH_RATIO x the route
  3. back to MANUAL
The pelvis must stay above 0.5 m throughout.
"""
import json
import math
import os
import signal
import socket
import sys
import threading
import time

import rclpy
from nav_msgs.msg import Odometry
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Int32, String

sys.path.insert(0, "/awesome-humanoid/pc/src/main")
from network_layer import CMD_AUTO, CMD_MANUAL, CMD_VEL, encode_cmd  # noqa: E402

OPERATOR = ("127.0.0.1", int(os.environ.get("OPERATOR_PORT", "8898")))
END_TOL_M = 0.5     # path_manager counts a waypoint reached inside its own tolerance
PATH_RATIO = 1.6    # walked / straight route (1.5 + 1.0 m): above it, it wandered


def wait_for(pred, timeout, what):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return
        time.sleep(0.1)
    raise AssertionError(f"timed out after {timeout}s waiting for {what}")


def main():
    rclpy.init()
    node = rclpy.create_node("g1_operator_check")
    st = {"zmin": 9.9, "walked": 0.0}

    def on_odom(m):
        p = m.pose.pose.position
        if "x" in st:
            st["walked"] += math.hypot(p.x - st["x"], p.y - st["y"])
        st.update(x=p.x, y=p.y, z=p.z, zmin=min(st["zmin"], p.z))
    node.create_subscription(Odometry, "/odom", on_odom, 10)
    node.create_subscription(Int32, "/control_mode", lambda m: st.update(mode=m.data), 10)
    node.create_subscription(String, "/path_manager/status",
                             lambda m: st.update(nav=json.loads(m.data)), 10)
    latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                         durability=DurabilityPolicy.TRANSIENT_LOCAL)
    wps_pub = node.create_publisher(String, "/path_manager/set_waypoints", latched)
    origin_pub = node.create_publisher(String, "/path_manager/reset_odom_origin", 10)
    stop = threading.Event()

    def spin():
        while not stop.is_set():
            rclpy.spin_once(node, timeout_sec=0.05)
    threading.Thread(target=spin, daemon=True).start()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(cmd, vx=0.0, vy=0.0, wz=0.0):
        sock.sendto(encode_cmd(cmd, vx, vy, wz), OPERATOR)

    try:
        wait_for(lambda: "x" in st and "mode" in st and "nav" in st, 60,
                 "/odom, /control_mode and /path_manager/status")
        send(CMD_MANUAL)
        wait_for(lambda: st["mode"] == 0, 5, "MANUAL")
        x0, y0 = st["x"], st["y"]
        st["zmin"] = st["z"]
        for _ in range(40):  # 4 s of W at 10 Hz, like holding the key
            send(CMD_VEL, 0.4)
            time.sleep(0.1)
        time.sleep(1.5)
        moved = math.hypot(st["x"] - x0, st["y"] - y0)
        print(f"1. MANUAL: console packets moved the robot {moved:.2f} m")
        assert moved >= 0.5, f"moved only {moved:.2f} m"

        origin_pub.publish(String(data="operator_check"))
        time.sleep(1.0)
        wps = [{"id": 0, "x": 0.0, "y": 0.0}, {"id": 1, "x": 1.5, "y": 0.0},
               {"id": 2, "x": 1.5, "y": 1.0}]
        wps_pub.publish(String(data=json.dumps(wps)))
        x1, y1, t1, w1 = st["x"], st["y"], time.monotonic(), st["walked"]
        send(CMD_AUTO)
        wait_for(lambda: st["mode"] == 1, 5, "AUTO")
        wait_for(lambda: st["nav"].get("finished") is False, 10, "the navigator to take the goals")
        wait_for(lambda: st["nav"].get("finished") is True, 60, "the navigator to finish")
        d = math.hypot(st["x"] - x1, st["y"] - y1)
        walked = st["walked"] - w1
        ex, ey = st["nav"]["robot_map"][:2]
        miss = math.hypot(ex - 1.5, ey - 1.0)
        print(f"2. AUTO: navigator reached both waypoints in {time.monotonic() - t1:.0f} s, "
              f"{d:.2f} m from where AUTO began (expected ~1.8), walked {walked:.2f} m "
              f"(route 2.5), ended {miss:.2f} m from the last waypoint")
        send(CMD_MANUAL)
        wait_for(lambda: st["mode"] == 0, 5, "MANUAL again")
        print(f"3. MANUAL again; pelvis z min {st['zmin']:.2f}")
        assert st["zmin"] > 0.5, "fell"
        assert 1.2 < d < 2.4, f"ended {d:.2f} m away, expected ~1.8"
        assert miss < END_TOL_M, f"ended {miss:.2f} m from the last waypoint"
        assert walked < PATH_RATIO * 2.5, f"walked {walked:.2f} m for a 2.5 m route: wandered"
        print("PASS")
        return 0
    except Exception as e:  # noqa: BLE001  any failure is a FAIL line + exit 1
        print(f"FAIL: {type(e).__name__}: {e}")
        return 1
    finally:
        send(CMD_MANUAL)
        stop.set()


if __name__ == "__main__":
    signal.signal(signal.SIGALRM, lambda *_: (print("FAIL: timeout", flush=True), os._exit(2)))
    signal.alarm(300)
    code = main()
    sys.stdout.flush()
    os._exit(code)

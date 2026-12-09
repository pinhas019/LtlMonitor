#!/usr/bin/env python3
"""End-to-end check, run as the compose `harness` service. Exit 0 = PASS.

  1. live:  a /monitor/verdict with no stale sources, fell_over ACCEPTED
  2. walk:  UDP vx 0.5 for 4 s into loco_server -> >= 1 m on /odom, fell_over stays
            ACCEPTED (no false alarm while walking upright)
  3. push:  ExternalWrenchPlugin shoves the pelvis sideways -> within 5 s fell_over leaves
            ACCEPTED and the intervention is no longer CONTINUE

/path_manager/status is a STAND-IN published here (AUTOMATIC/following): the pc
navigator does not run against the sim, so the nav formula is not evidence.
"""
import json
import os
import signal
import socket
import struct
import sys
import threading
import time

import rclpy
from builtin_interfaces.msg import Duration
from mujoco_ros2_control_msgs.msg import ExternalWrench
from mujoco_ros2_control_msgs.srv import ApplyExternalWrench
from nav_msgs.msg import Odometry
from std_msgs.msg import String

PORT = int(os.environ.get("LOCO_UDP_PORT", "18891"))
STATUS = json.dumps({"mode": "AUTOMATIC", "state": "following", "finished": False,
                     "num_waypoints": 1, "current_target_idx": 0})
PUSH_N, PUSH_S = 600.0, 0.3


def wait_for(pred, timeout, what):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        hit = pred()
        if hit:
            return hit
        time.sleep(0.1)
    raise AssertionError(f"timed out after {timeout}s waiting for {what}")


def fm(v, name):
    return next(f["status"] for f in v["failure_modes"] if f["name"] == name)


def push_service(node):
    """The ExternalWrenchPlugin's ~/apply_wrench, whatever node it hangs off."""
    names = [n for n, t in node.get_service_names_and_types()
             if n.endswith("/apply_wrench") and "mujoco_ros2_control_msgs/srv/ApplyExternalWrench" in t]
    return names[0] if names else None


def main():
    rclpy.init()
    node = rclpy.create_node("g1_sim_harness")
    verdicts, odom = [], {}
    status_pub = node.create_publisher(String, "/path_manager/status", 10)
    node.create_subscription(String, "/monitor/verdict",
                             lambda m: verdicts.append(json.loads(m.data)), 10)
    node.create_subscription(Odometry, "/odom", lambda m: odom.update(
        x=m.pose.pose.position.x, z=m.pose.pose.position.z), 10)
    stop = threading.Event()

    def spin():
        last = 0.0
        while not stop.is_set():
            rclpy.spin_once(node, timeout_sec=0.05)
            if time.monotonic() - last >= 0.2:  # 5 Hz, the slot's expected rate
                status_pub.publish(String(data=STATUS))
                last = time.monotonic()
    threading.Thread(target=spin, daemon=True).start()

    try:
        live = wait_for(lambda: next((v for v in reversed(verdicts)
                                      if not v["risk"]["stale_sources"]), None), 120,
                        "a verdict with no stale sources")
        assert fm(live, "fell_over") == "ACCEPTED", live
        print(f"1. live: phase={live['phase']} verdict={live['verdict']} fell_over=ACCEPTED")

        x0, n0 = odom["x"], len(verdicts)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for _ in range(80):  # 4 s at 20 Hz
            sock.sendto(struct.pack("<3f", 0.5, 0.0, 0.0), ("127.0.0.1", PORT))
            time.sleep(0.05)
        time.sleep(2.0)
        walked, during = odom["x"] - x0, verdicts[n0:]
        assert walked >= 1.0, f"walked only {walked:.2f} m"
        assert odom["z"] > 0.5, f"fell while walking (pelvis z={odom['z']:.2f})"
        assert during and all(fm(v, "fell_over") == "ACCEPTED" for v in during), \
            "fell_over fired while walking upright"
        print(f"2. walked {walked:.2f} m; {len(during)} verdicts, fell_over stayed ACCEPTED")

        srv = wait_for(lambda: push_service(node), 10, "the apply_wrench service")
        cli = node.create_client(ApplyExternalWrench, srv)
        req = ApplyExternalWrench.Request()
        w = ExternalWrench()
        w.wrench.header.frame_id = "pelvis"  # the plugin reads the body name here; force is body-frame
        w.wrench.wrench.force.y = PUSH_N
        w.duration = Duration(sec=0, nanosec=int(PUSH_S * 1e9))
        req.wrenches.external_wrenches = [w]
        n1 = len(verdicts)
        cli.call_async(req)  # blocks server-side for the duration; don't wait on it
        fell = wait_for(lambda: next((v for v in verdicts[n1:]
                                      if fm(v, "fell_over") != "ACCEPTED"), None), 8,
                        "fell_over to fire after the push")
        assert odom["z"] < 0.5, f"the push did not topple the sim (z={odom['z']:.2f})"
        act = wait_for(lambda: next((v["intervention"]["action"] for v in verdicts[n1:]
                                     if v["intervention"]["action"] != "CONTINUE"), None), 5,
                       "an intervention other than CONTINUE")
        print(f"3. pushed {PUSH_N:.0f} N for {PUSH_S}s via {srv}: fell_over={fm(fell, 'fell_over')} "
              f"verdict={fell['verdict']} intervention={act}")
        print("PASS")
        return 0
    except AssertionError as e:
        print(f"FAIL: {e}")
        return 1
    finally:
        stop.set()


def _hung(*_):
    print("FAIL: harness exceeded 300 s (DDS hang?)", flush=True)
    os._exit(2)


if __name__ == "__main__":
    signal.signal(signal.SIGALRM, _hung)
    signal.alarm(300)  # a hang must fail, not stall CI
    code = main()
    sys.stdout.flush()
    os._exit(code)  # skip rclpy teardown under the spin thread (it aborts: exit 139)

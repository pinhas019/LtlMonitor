#!/usr/bin/env python3
"""Small Tk panel beside the MuJoCo viewer: Fit (camera on the scene center), Robot
(show/hide it), Reset robot (/sim/reset_robot: back on its feet at the start), and Map
(/sim/select_map: the sim reloads with that map; the list comes from /sim/maps). It presses the viewer's own keys with xdotool, so simulate is unchanged:
  Ctrl+A  align the free camera to the model's center/extent (mjv_defaultFreeCamera)
  3       toggle geom group 3, where make_scene.py puts the robot (hidden from the camera)
Each time a viewer window appears (start, sim restart) it shows the robot and fits. Key 3
is a toggle: restarting the panel alone hides the robot again (press Show/hide robot).
"""
import subprocess
import tkinter as tk

WINDOW = "^MuJoCo :"     # simulate's title: "MuJoCo : <model name>"


def press(*keys, run=subprocess.run):
    """Focus the viewer and send keys. -> True when the window was found."""
    return run(["xdotool", "search", "--name", WINDOW, "windowactivate", "--sync",
                "key", *keys], capture_output=True, timeout=5).returncode == 0


def window(run=subprocess.run):
    """-> the viewer's X window id, or "" when it is not open."""
    r = run(["xdotool", "search", "--name", WINDOW], capture_output=True, text=True, timeout=5)
    return r.stdout.split()[0] if r.returncode == 0 and r.stdout.split() else ""


class Ros:
    """The panel's ROS side: reset and map requests to the sim, the map list from it."""

    def __init__(self):
        import json

        import rclpy
        from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
        from std_msgs.msg import String
        rclpy.init()
        self.rclpy, self.String, self.maps = rclpy, String, None
        self.node = rclpy.create_node("viewer_panel")
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                             reliability=ReliabilityPolicy.RELIABLE)
        self.node.create_subscription(String, "/sim/maps",
                                      lambda m: setattr(self, "maps", json.loads(m.data)), latched)
        self.reset_pub = self.node.create_publisher(String, "/sim/reset_robot", 1)
        self.map_pub = self.node.create_publisher(String, "/sim/select_map", 1)

    def spin(self):
        self.rclpy.spin_once(self.node, timeout_sec=0)

    def reset(self):
        self.reset_pub.publish(self.String(data="panel"))
        return "reset asked"

    def select(self, name):
        if not name or not self.maps:
            return "no map list from the sim yet"
        if name == self.maps["current"]:
            return f"{name} is loaded"
        self.map_pub.publish(self.String(data=name))
        return f"loading {name} (the sim restarts)"


def main():
    root = tk.Tk()
    root.title("Viewer")
    status = tk.StringVar(value="waiting for the MuJoCo window")

    def do(*keys):
        status.set("ok" if press(*keys) else "MuJoCo window not found")

    tk.Button(root, text="Fit scene", width=14, command=lambda: do("ctrl+a")).pack(padx=8, pady=4)
    tk.Button(root, text="Show/hide robot", width=14, command=lambda: do("3")).pack(padx=8, pady=4)
    ros = Ros()
    tk.Button(root, text="Reset robot", width=14,
              command=lambda: status.set(ros.reset())).pack(padx=8, pady=4)
    chosen = tk.StringVar(value="")
    menu = tk.OptionMenu(root, chosen, "")
    menu.config(width=12)
    menu.pack(padx=8, pady=(8, 0))
    tk.Button(root, text="Load map", width=14,
              command=lambda: status.set(ros.select(chosen.get()))).pack(padx=8, pady=4)
    tk.Label(root, textvariable=status).pack(padx=8, pady=4)
    shown = {"maps": None}

    def poll_ros():
        ros.spin()
        if ros.maps and ros.maps != shown["maps"]:
            shown["maps"] = ros.maps
            menu["menu"].delete(0, "end")
            for name in ros.maps["maps"]:
                menu["menu"].add_command(label=name, command=lambda n=name: chosen.set(n))
            chosen.set(ros.maps["current"])
        root.after(200, poll_ros)

    root.after(200, poll_ros)

    seen = {"wid": ""}

    def watch():   # each new viewer window (sim restart) starts with the robot hidden
        wid = window()
        if wid and wid != seen["wid"] and press("3", "ctrl+a"):
            seen["wid"] = wid
            status.set("robot shown")
        root.after(2000, watch)

    root.after(2000, watch)
    root.mainloop()


def selftest():
    calls = []
    ok = lambda a, **k: calls.append(a) or type("R", (), {"returncode": 0})()
    missing = lambda a, **k: type("R", (), {"returncode": 1})()
    assert press("3", "ctrl+a", run=ok) and calls[0][-3:] == ["key", "3", "ctrl+a"]
    assert calls[0][:4] == ["xdotool", "search", "--name", WINDOW]
    assert not press("3", run=missing)
    found = lambda a, **k: type("R", (), {"returncode": 0, "stdout": "123\n456\n"})()
    assert window(run=found) == "123" and window(run=missing) == ""
    print("viewer_panel selftest ok")


if __name__ == "__main__":
    import sys
    selftest() if "--selftest" in sys.argv else main()

#!/usr/bin/env python3
"""Small Tk panel beside the MuJoCo viewer: Fit (camera on the scene center) and Robot
(show/hide it). It presses the viewer's own keys with xdotool, so simulate is unchanged:
  Ctrl+A  align the free camera to the model's center/extent (mjv_defaultFreeCamera)
  3       toggle geom group 3, where make_scene.py puts the robot (hidden from the camera)
On start it shows the robot once the viewer window exists. Key 3 is a toggle: restarting
the panel without the sim hides the robot again (press Show/hide robot).
"""
import subprocess
import tkinter as tk

WINDOW = "^MuJoCo :"     # simulate's title: "MuJoCo : <model name>"


def press(*keys, run=subprocess.run):
    """Focus the viewer and send keys. -> True when the window was found."""
    return run(["xdotool", "search", "--name", WINDOW, "windowactivate", "--sync",
                "key", *keys], capture_output=True, timeout=5).returncode == 0


def main():
    root = tk.Tk()
    root.title("Viewer")
    status = tk.StringVar(value="waiting for the MuJoCo window")

    def do(*keys):
        status.set("ok" if press(*keys) else "MuJoCo window not found")

    tk.Button(root, text="Fit scene", width=14, command=lambda: do("ctrl+a")).pack(padx=8, pady=4)
    tk.Button(root, text="Show/hide robot", width=14, command=lambda: do("3")).pack(padx=8, pady=4)
    tk.Label(root, textvariable=status).pack(padx=8, pady=4)

    def first_show():   # the robot starts hidden (group 3); show it and fit once
        if press("3", "ctrl+a"):
            status.set("robot shown")
        else:
            root.after(2000, first_show)

    root.after(2000, first_show)
    root.mainloop()


def selftest():
    calls = []
    ok = lambda a, **k: calls.append(a) or type("R", (), {"returncode": 0})()
    missing = lambda a, **k: type("R", (), {"returncode": 1})()
    assert press("3", "ctrl+a", run=ok) and calls[0][-3:] == ["key", "3", "ctrl+a"]
    assert calls[0][:4] == ["xdotool", "search", "--name", WINDOW]
    assert not press("3", run=missing)
    print("viewer_panel selftest ok")


if __name__ == "__main__":
    import sys
    selftest() if "--selftest" in sys.argv else main()

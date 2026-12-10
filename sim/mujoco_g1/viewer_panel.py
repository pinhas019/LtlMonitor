#!/usr/bin/env python3
"""Small Tk panel beside the MuJoCo viewer: Fit (camera on the scene center) and Robot
(show/hide it). It presses the viewer's own keys with xdotool, so simulate is unchanged:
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


def main():
    root = tk.Tk()
    root.title("Viewer")
    status = tk.StringVar(value="waiting for the MuJoCo window")

    def do(*keys):
        status.set("ok" if press(*keys) else "MuJoCo window not found")

    tk.Button(root, text="Fit scene", width=14, command=lambda: do("ctrl+a")).pack(padx=8, pady=4)
    tk.Button(root, text="Show/hide robot", width=14, command=lambda: do("3")).pack(padx=8, pady=4)
    tk.Label(root, textvariable=status).pack(padx=8, pady=4)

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

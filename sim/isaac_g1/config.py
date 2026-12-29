"""Compose configs/app/<name>.yaml with the robot, env and sensor files it names. No Isaac here."""
import os

import yaml

CONFIGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "configs")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _part(root, kind, name):
    path = os.path.join(root, kind, f"{name}.yaml")
    if not os.path.isfile(path):
        have = sorted(f[:-5] for f in os.listdir(os.path.join(root, kind)) if f.endswith(".yaml"))
        raise FileNotFoundError(f"no {kind} config {name!r}; have: {have}")
    cfg = _read(path)
    if "map" in cfg:  # paths in a config are relative to that config
        cfg["map"] = os.path.normpath(os.path.join(os.path.dirname(path), cfg["map"]))
    return cfg


def _set(cfg, dotted, value):
    *parents, leaf = dotted.split(".")
    node = cfg
    for key in parents:
        node = node[key]
    if leaf not in node:
        raise KeyError(f"--set {dotted}: no such setting; have: {sorted(node)}")
    node[leaf] = value


def load(app="default", overrides=(), root=CONFIGS):
    """overrides: "robot=h1" swaps a whole part, "stream.signal_port=49200" one value."""
    pairs = [(k, yaml.safe_load(v)) for k, v in (o.split("=", 1) for o in overrides)]
    cfg = _part(root, "app", app)
    for key, value in pairs:
        if "." not in key:
            _set(cfg, key, value)
    cfg["robot"] = _part(root, "robot", cfg["robot"])
    cfg["env"] = _part(root, "env", cfg["env"])
    cfg["sensors"] = {name: _part(root, "sensor", name) for name in cfg["sensors"]}
    for key, value in pairs:
        if "." in key:
            _set(cfg, key, value)
    missing = {s["mount"] for s in cfg["sensors"].values()} - set(cfg["robot"]["mounts"])
    if missing:
        raise ValueError(f"the robot config has no mount for: {sorted(missing)}")
    return cfg

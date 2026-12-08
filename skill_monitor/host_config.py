"""The host's side of the contract: ONE YAML file a host writes to run this monitor.

This repo names no robot's topics. A descriptor (skill_monitor/adapters/*.json) declares
input SLOTS -- what message type, decoded how, read for which fields, how fresh -- and
skill_monitor/interface/inputs.yaml lists them per adapter. The host binds each slot to
one of its topics here:

    interface: 1                  # the contract's major version (inputs.yaml `interface`)
    adapter: real_g1              # a profile of inputs.yaml
    spec: formulas_g1.json        # the skill spec (a bare name, see skill_monitor.spec_path)
    tick_hz: 1.0                  # optional
    inputs:                       # slot -> its topic on this host
      odom:   {topic: /my/odom}
      points: {topic: /my/points, qos: sensor_data}

Strict: an unknown key, slot or adapter, a wrong interface version, or a required slot
left unbound is an error, reported all at once. Outputs need no config: they are fixed
by the contract (skill_monitor/interface/outputs.yaml); remap them with ROS if needed.

    python3 -m skill_monitor.host_config check host.yaml    # exit 1 + the problems
    python3 -m skill_monitor.host_config args  host.yaml    # adapter, spec, tick_hz lines
"""

from __future__ import annotations

import sys

import skill_monitor
from skill_monitor.core import adapter_spec

#: Bumped on any breaking change to this file's shape or to a profile's slots.
INTERFACE = 1
KEYS = {"interface", "adapter", "spec", "tick_hz", "inputs"}


def problems(doc) -> list:
    """Everything wrong with a host config, as human-readable lines; [] = valid."""
    if not isinstance(doc, dict):
        return [f"the host config must be a mapping, got {type(doc).__name__}"]
    out = [f"unknown key {k!r} (allowed: {sorted(KEYS)})" for k in sorted(set(doc) - KEYS)]
    if doc.get("interface") != INTERFACE:
        out.append(f"interface: {doc.get('interface')!r}, this monitor implements {INTERFACE}")
    tick = doc.get("tick_hz", 1.0)
    if isinstance(tick, bool) or not isinstance(tick, (int, float)) or tick <= 0:
        out.append(f"tick_hz: {tick!r} is not a number > 0")
    spec = doc.get("spec")
    if not isinstance(spec, str) or not spec:
        out.append("spec: missing (a spec file name, e.g. formulas_g1.json)")
    else:
        try:
            skill_monitor.spec_path(spec)
        except FileNotFoundError as e:
            out.append(f"spec: {e}")
    adapter = doc.get("adapter")
    if adapter not in adapter_spec.available():
        out.append(f"adapter: {adapter!r} is not one of {adapter_spec.available()}")
        return out
    try:
        spec_ = adapter_spec.load(adapter, bindings=doc.get("inputs") or {})
    except ValueError as e:
        return out + [f"inputs: {e}"]
    missing = adapter_spec.unbound_required(spec_)
    if missing:
        out.append(f"inputs: required slot(s) {missing} of adapter {adapter!r} are not bound")
    return out


def parse(doc) -> dict:
    """The validated config with its defaults filled in; ValueError lists every problem."""
    found = problems(doc)
    if found:
        raise ValueError("host config:\n  " + "\n  ".join(found))
    return {"interface": INTERFACE, "adapter": doc["adapter"], "spec": doc["spec"],
            "tick_hz": float(doc.get("tick_hz", 1.0)), "inputs": doc.get("inputs") or {}}


def load(path) -> dict:
    import yaml
    with open(path, encoding="utf-8") as f:
        try:
            doc = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise ValueError(f"host config {path}: not YAML: {e}") from e
    return parse(doc)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2 or argv[0] not in ("check", "args"):
        print("usage: python3 -m skill_monitor.host_config check|args FILE", file=sys.stderr)
        return 2
    try:
        cfg = load(argv[1])
    except (OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    if argv[0] == "args":
        print(cfg["adapter"]); print(cfg["spec"]); print(cfg["tick_hz"])
    else:
        print(f"ok: adapter {cfg['adapter']}, spec {cfg['spec']}, "
              f"{len(cfg['inputs'])} input(s) bound")
    return 0


if __name__ == "__main__":
    sys.exit(main())

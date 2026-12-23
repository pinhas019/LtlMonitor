#!/usr/bin/env python3
"""Seed the sim's two local/ dirs, as tools/install.sh does on the robot and the pc.

  <robot_local>/local.yaml   robot.agent.token, the robot services' ROS/SDK paths of this
                             image, every host link on loopback (iface lo)
  <robot_local>/tls/         agent.crt + agent.key: a throwaway self-signed sim cert
  <pc_local>/local.yaml      the same loopback links, pc.agent {token, cert_sha256}
  <pc_local>/<name>.yaml     for every top-level key of nav/console_overlay.yaml
                             (path_manager, pick_place): the pc's host-tuned copy, the
                             release's file with the sim's differences on top
  <pc_local>/<other>.yaml    every other config/pc file holding @{key} references, with
                             them expanded (as earlier releases seeded the real pc's)

Every address is 127.0.0.1: the console, its rows and the agent can only ever reach this
machine. A seeded file is never overwritten (the host's tuning wins, as on the pc);
delete it to re-seed. The token and cert are sim-only: the real G1 has its own.
    seed_local.py <config dir> <sim_overlay.yaml> <robot_local> <pc_local>
"""
import hashlib
import os
import re
import secrets
import ssl
import subprocess
import sys

import yaml

LOOP = {"addr": "127.0.0.1", "iface": "lo"}


def loopback_hosts(cfg):
    """Every link of every host in the release's system.yaml -> 127.0.0.1 on lo; the G1's
    SDK where this image has it. The SAME block on both sides: the pc pushes its system
    config and the agent answers the digest it runs, with its own local.yaml on top."""
    hosts = {h: {"links": {n: dict(LOOP) for n in v.get("links", {})}}
             for h, v in (cfg.get("hosts") or {}).items()}
    hosts.setdefault("g1", {})["sdk_path"] = "/opt/unitree_sdk2_python"
    return hosts


def expand_refs(text, get):
    """@{key} -> its path (paths.yaml). pc 1.0.27 reads its local/ copies literally; the
    real pc's were seeded with paths by earlier releases."""
    return re.sub(r"@\{([\w.]+)\}", lambda m: str(get(m.group(1))), text)


# Every other address of the release's config (audited 2026-12-13 against config 1.0.48:
# a walk of both merged configs for IPv4 outside 127/8). System keys go on both sides
# (the pushed config's digest must match); robot.* only on the robot's.
LOOPBACK_SYSTEM = {
    "linkswitch": {"subnet": "127.0.0.0", "hosts": {"thor": "127.0.0.1", "g1": "127.0.0.1"}},
    "sensor_hotplug": {"roles": {"lidar": {"addr": "127.0.0.1"}}},
}
LOOPBACK_ROBOT = {"hands": {"addresses": {"left": "127.0.0.1", "right": "127.0.0.1"}},
                  "rf": {"traffic_target": "127.0.0.1"}}


def robot_yaml(cfg, token):
    hosts = loopback_hosts(cfg)
    return {"hosts": hosts, **LOOPBACK_SYSTEM,
            "robot": {**LOOPBACK_ROBOT, "agent": {"token": token},
                      "services": {"unitree_ros2_setup": "/opt/ros/humble/setup.bash",
                                   "unitree_ros2_install": "/opt/ros/humble/setup.bash",
                                   "sdk_python": "python3"}}}


def pc_yaml(cfg, token, pin):
    return {"active": {"robot": "cable"}, "hosts": loopback_hosts(cfg), **LOOPBACK_SYSTEM,
            "pc": {"agent": {"token": token, "cert_sha256": pin}}}


def path_getter(cdir):
    """The release's own resolver (robot/lib/relink_paths.py) over config/paths.yaml."""
    sys.path.insert(0, os.path.join(os.environ.get("ROBOT_REPO", "/awesome-humanoid/robot"), "lib"))
    import relink_paths
    return relink_paths.Paths.load(file=os.path.join(cdir, "paths.yaml")).get


def cert_pin(crt):
    with open(crt, encoding="utf-8") as f:
        der = ssl.PEM_cert_to_DER_cert(f.read())
    return hashlib.sha256(der).hexdigest()


def write_once(path, data):
    if os.path.exists(path):
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, sort_keys=False)
    os.replace(path + ".new", path)
    return True


def main(cdir, overlay, robot_local, pc_local, run=subprocess.run):
    with open(os.path.join(cdir, "system.yaml"), encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    tls = os.path.join(robot_local, "tls")
    crt, key = os.path.join(tls, "agent.crt"), os.path.join(tls, "agent.key")
    if not os.path.exists(crt):
        os.makedirs(tls, exist_ok=True)
        run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "3650",
             "-subj", "/CN=g1-sim-agent", "-keyout", key, "-out", crt], check=True,
            capture_output=True)
    rl = os.path.join(robot_local, "local.yaml")
    token = None
    if os.path.exists(rl):
        with open(rl, encoding="utf-8") as f:
            token = ((yaml.safe_load(f) or {}).get("robot", {}).get("agent", {}) or {}).get("token")
    token = token or secrets.token_hex(16)
    write_once(rl, robot_yaml(cfg, token))
    pl = os.path.join(pc_local, "local.yaml")
    write_once(pl, pc_yaml(cfg, token, cert_pin(crt)))
    get = path_getter(cdir)
    with open(overlay, encoding="utf-8") as f:
        sim = yaml.safe_load(f) or {}       # file stem -> that file's section, the sim's changes
    for name in sorted(os.listdir(os.path.join(cdir, "pc"))):
        src = os.path.join(cdir, "pc", name)
        dst = os.path.join(pc_local, name)
        if not name.endswith(".yaml") or os.path.exists(dst):
            continue
        with open(src, encoding="utf-8") as f:
            text = f.read()
        stem = name[:-len(".yaml")]
        if stem in sim:
            data = yaml.safe_load(expand_refs(text, get))
            data[stem].update(sim[stem])
            write_once(dst, data)
        elif "@{" in text:
            with open(dst + ".new", "w", encoding="utf-8") as f:
                f.write(expand_refs(text, get))
            os.replace(dst + ".new", dst)
    print(f"seeded: {robot_local}, {pc_local} (agent pin {cert_pin(crt)[:12]}...)")


if __name__ == "__main__":
    main(*sys.argv[1:])

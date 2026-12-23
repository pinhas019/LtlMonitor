#!/usr/bin/env python3
"""`docker` for the sim's pc container: the console's rows run as they do on the real pc.

On the real pc each console row is `sudo docker run ... trav:<image> <payload>`, the
release mounted at /workspaces/TRAV. In the sim's pc container that release is already
mounted at the same path and the container has the trav images' dependencies, so this
runs the PAYLOAD as a local process, tracked by --name, instead of a container. The
row scripts, their arguments and their payloads are the live code, unchanged.

Verbs: run [-d], exec, rm -f, inspect -f {{.State.Running}}, start, image inspect,
info, ps -q, compose (refused). Anything else fails loudly: a verb this does not
model must not pass silently.

Safety: a payload naming a non-loopback IPv4 address is refused (the real G1 and Thor
live on 192.168.x; the robot's agent is reached only through 127.0.0.1 here).
-e RMW_IMPLEMENTATION / CYCLONEDDS_URI are dropped: the rows join the sim's ROS graph
(its domain, localhost), not the lab's generated profiles.
ponytail: one process per "container", no isolation; enough for the rows' semantics.
"""
import ipaddress
import json
import os
import re
import signal
import subprocess
import sys

STATE = os.environ.get("DOCKER_SIM_STATE", "/tmp/docker-sim")
IMAGES = set(os.environ.get("DOCKER_SIM_IMAGES", "trav:agx trav:latest trav:vtk-tk trav:pick").split())
DROP_ENV = {"RMW_IMPLEMENTATION", "CYCLONEDDS_URI"}
# docker run / exec options: name -> takes a value
RUN_OPTS = {"-d": False, "--detach": False, "-i": False, "-t": False, "-it": False, "-ti": False,
            "--rm": False, "--privileged": False, "--init": False,
            "--name": True, "--network": True, "--net": True, "--runtime": True, "--group-add": True,
            "--user": True, "-u": True, "-e": True, "--env": True, "-v": True, "--volume": True,
            "-w": True, "--workdir": True, "--memory": True, "--gpus": True, "--ipc": True,
            "--shm-size": True, "--device": True, "--entrypoint": True, "--pid": True,
            "--ulimit": True, "--cap-add": True, "--security-opt": True, "--restart": True}
EXEC_OPTS = {"-d": False, "-i": False, "-t": False, "-it": False, "-ti": False,
             "-e": True, "--env": True, "-w": True, "--workdir": True, "-u": True, "--user": True}
IPV4 = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.])")


class Refused(Exception):
    pass


def parse(args, table):
    """argv after the verb -> (options list of (flag, value), rest). Stops at the first
    non-option (the image, or the container name for exec)."""
    opts, i = [], 0
    while i < len(args) and args[i].startswith("-"):
        a = args[i]
        flag, _, inline = a.partition("=") if a.startswith("--") else (a, "", "")
        if flag not in table:
            raise Refused(f"docker-sim: option {a!r} is not modelled")
        if table[flag] and not inline:
            i += 1
            if i >= len(args):
                raise Refused(f"docker-sim: {flag} needs a value")
            inline = args[i]
        opts.append((flag, inline if table[flag] else ""))
        i += 1
    return opts, args[i:]


def check_addresses(argv):
    for word in argv:
        for m in IPV4.findall(word):
            try:
                ip = ipaddress.ip_address(m)
            except ValueError:
                continue
            if not (ip.is_loopback or ip.is_unspecified):
                raise Refused(f"docker-sim: refusing {m} in the payload: the sim never reaches "
                              "a real address (the G1 is 127.0.0.1 here)")


def env_from(opts, base):
    env = dict(base)
    for flag, v in opts:
        if flag in ("-e", "--env"):
            k, eq, val = v.partition("=")
            if k in DROP_ENV:
                continue
            if eq:
                env[k] = val
            elif k in base:
                env[k] = base[k]
    return env


def opt(opts, *flags, default=None):
    vals = [v for f, v in opts if f in flags]
    return vals[-1] if vals else default


def state_path(name):
    return os.path.join(STATE, f"{name}.json")


def load(name):
    try:
        with open(state_path(name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save(name, rec):
    os.makedirs(STATE, exist_ok=True)
    tmp = state_path(name) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f)
    os.replace(tmp, state_path(name))


def alive(rec):
    if not rec:
        return False
    try:
        os.kill(rec["pid"], 0)
    except (ProcessLookupError, PermissionError):
        return False
    try:  # a zombie (exited, not reaped) is not running
        with open(f"/proc/{rec['pid']}/stat", encoding="utf-8") as f:
            return f.read().split(") ", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def kill(name):
    rec = load(name)
    if alive(rec):
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(rec["pgid"], sig)
            except ProcessLookupError:
                break
            for _ in range(30):
                if not alive(rec):
                    break
                import time
                time.sleep(0.1)
            if not alive(rec):
                break
    try:
        os.remove(state_path(name))
    except OSError:
        pass


def cmd_run(args, environ, execvpe=os.execvpe, popen=subprocess.Popen, getpid=os.getpid, chdir=os.chdir):
    opts, rest = parse(args, RUN_OPTS)
    if not rest:
        raise Refused("docker-sim: run needs an image")
    image, payload = rest[0], rest[1:]
    if image not in IMAGES:
        print(f"Unable to find image '{image}' locally (docker-sim: the sim has {sorted(IMAGES)})",
              file=sys.stderr)
        return 125
    net = opt(opts, "--network", "--net", default="host")
    if net != "host":
        raise Refused(f"docker-sim: --network {net} is not modelled (the rows use host)")
    entry = opt(opts, "--entrypoint")
    payload = ([entry] if entry else []) + payload
    if not payload:
        raise Refused(f"docker-sim: {image} has no default command here; give one")
    check_addresses(payload)
    name = opt(opts, "--name") or f"anon{getpid()}"
    if alive(load(name)):
        print(f"docker: Error response from daemon: Conflict. The container name \"/{name}\" "
              "is already in use.", file=sys.stderr)
        return 125
    env = env_from(opts, environ)
    cwd = opt(opts, "-w", "--workdir", default=environ.get("PWD", "/"))
    if any(f in ("-d", "--detach") for f, _ in opts):
        p = popen(payload, env=env, cwd=cwd, start_new_session=True,
                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        save(name, {"pid": p.pid, "pgid": p.pid, "env": env, "cwd": cwd, "image": image})
        print(f"sim-{name}")
        return 0
    pid = getpid()
    save(name, {"pid": pid, "pgid": os.getpgid(pid), "env": env, "cwd": cwd, "image": image})
    chdir(cwd)
    execvpe(payload[0], payload, env)  # same pid: `rm -f name` kills this row
    return 0


def cmd_exec(args, environ, execvpe=os.execvpe, chdir=os.chdir):
    opts, rest = parse(args, EXEC_OPTS)
    if len(rest) < 2:
        raise Refused("docker-sim: exec needs a container and a command")
    name, payload = rest[0], rest[1:]
    rec = load(name)
    if not alive(rec):
        print(f"Error response from daemon: No such container: {name}", file=sys.stderr)
        return 1
    check_addresses(payload)
    env = env_from(opts, {**rec["env"], **{k: environ[k] for k in ("DISPLAY", "XAUTHORITY") if k in environ}})
    chdir(opt(opts, "-w", "--workdir", default=rec["cwd"]))
    execvpe(payload[0], payload, env)
    return 0


def main(argv, environ=os.environ):
    if not argv:
        print("docker-sim: no verb", file=sys.stderr)
        return 2
    verb, args = argv[0], argv[1:]
    try:
        if verb == "run":
            return cmd_run(args, environ)
        if verb == "exec":
            return cmd_exec(args, environ)
        if verb == "rm":
            for name in [a for a in args if not a.startswith("-")]:
                kill(name)
            return 0
        if verb == "stop":
            for name in [a for a in args if not a.startswith("-")]:
                kill(name)
            return 0
        if verb == "inspect":
            names = [a for a in args if not a.startswith("-") and not a.startswith("{{")]
            fmt = args[args.index("-f") + 1] if "-f" in args else ""
            rec = load(names[-1]) if names else None
            if rec is None:
                print(f"Error: No such object: {names[-1] if names else ''}", file=sys.stderr)
                return 1
            print("true" if alive(rec) else "false") if "Running" in fmt else print(json.dumps([rec]))
            return 0
        if verb == "start":
            names = [a for a in args if not a.startswith("-")]
            print(f"Error response from daemon: No such container: {names[0] if names else ''}",
                  file=sys.stderr)
            return 1
        if verb == "image" and args[:1] == ["inspect"]:
            return 0 if all(a in IMAGES for a in args[1:] if not a.startswith("-")) else 1
        if verb == "info":
            print("Runtimes: runc\n(docker-sim: the sim's pc container)")
            return 0
        if verb == "ps":
            names = sorted(n[:-5] for n in os.listdir(STATE) if n.endswith(".json")) \
                if os.path.isdir(STATE) else []
            print("\n".join(n for n in names if alive(load(n))))
            return 0
        if verb == "compose":
            print("docker-sim: compose is not modelled. The only compose service the console starts "
                  "is the pan-tilt head (trav_head); the G1 has no head servo.", file=sys.stderr)
            return 1
    except Refused as e:
        print(str(e), file=sys.stderr)
        return 126
    print(f"docker-sim: verb {verb!r} is not modelled", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

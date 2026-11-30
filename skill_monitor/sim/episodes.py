"""Recorded episodes as topics, and the monitor run over them.

The monitor sees an episode exactly as a subscriber would: each 50 Hz record is split
into RAW sensor topics (joint states, hand joint states, IMU gravity, odometry, hand
contact forces) and the camera frames arrive on the image topic, each at the time it
was received. Simulator ground truth and the stack's own outputs are never put on a
topic (`raw_messages`). It knows the skill only through its spec and the robot only
through its adapter; the episode's outcome labels are never shown to it, so they
stay ground truth.

    python3 -m skill_monitor.sim.episodes eval <dataset_dir> [--out results.csv] [--traces DIR]
    python3 -m skill_monitor.sim.viewer <dataset_dir> --results results.csv --traces DIR
    python3 -m skill_monitor.sim.episodes play <ep_dir>          # live, needs rclpy

`eval` needs spot (the monitor image); `play` needs rclpy. Everything else here is
pure Python and is tested with an injected monitor.

Freshness (`<source>_fresh`) comes from the source clocks through
`AdapterSpec.freshness_keys`, the same call the live evaluator makes.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import json
import sys
from pathlib import Path

from skill_monitor.backend.adapters.base import Freshness
from skill_monitor.core import adapter_spec, spec_contract

ADAPTER = "g1_pick_place_sim"
SPEC = Path(__file__).resolve().parent.parent / "specs" / "formulas_g1_bottle_grab.json"
#: The skill description says an episode runs 25 s and the stack publishes the whole
#: time, so the monitor keeps ticking to 25 s even when the topics stop earlier. Read
#: from the spec's `horizon_success.at_s`.
HORIZON_S = json.load(open(SPEC, encoding="utf-8"))["horizon_success"]["at_s"]
FRESH_S = 1.0


def raw_messages(record: dict) -> list:
    """One 50 Hz record -> (source_id, message) per RAW sensor topic.

    The one place a recorded field can reach a topic, and so the one place the rule is
    enforced: raw sensors only. The bottle's world pose (simulator ground truth) and the
    stack's own outputs (controller mode, VLA/RL internals) are never copied out. Each
    message is a dict shaped like its ROS type, so the adapter's field paths read it
    the same way they read the live message (`play` turns it into that message)."""
    root = record["root"]                                   # [x y z qw qx qy qz]
    return [
        ("joints", {"position": record["body_q"], "velocity": record["body_dq"]}),
        ("hands", {"position": record["hand_q"]["left"] + record["hand_q"]["right"]}),
        ("imu", {"vector": dict(zip("xyz", record["projected_gravity"]))}),
        ("odom", {"pose": {"position": dict(zip("xyz", root[:3])),
                           "orientation": dict(zip("wxyz", root[3:7]))}}),
        ("contacts", {"data": record["contact_forces"]}),
    ]


def events(ep_dir) -> list:
    """(t, source_id, message) in arrival order; t in SIM seconds from the first record.

    Sim time, not wall: the episode's 25 s and the dataset's `seconds` are sim time,
    and wall time drifts from it by up to 4 s in this data. Frames carry only wall
    stamps, so each is placed at the sim time of the last record written at or
    before it arrived."""
    ep = Path(ep_dir)
    state = [json.loads(line) for line in open(ep / "steps.jsonl", encoding="utf-8") if line.strip()]
    if not state:
        return []
    s0 = state[0]["sim_time"]
    out = [(r["sim_time"] - s0, sid, msg) for r in state for sid, msg in raw_messages(r)]
    walls = [r["wall"] for r in state]
    frames = ep / "frames.jsonl"
    if frames.exists():
        for line in open(frames, encoding="utf-8"):
            if line.strip():
                f = json.loads(line)
                i = max(0, bisect.bisect_right(walls, f["received_wall"]) - 1)
                out.append((state[i]["sim_time"] - s0, "camera",
                            {"format": "jpeg", "file": str(ep / "frames" / f["file"])}))
    out.sort(key=lambda e: e[0])
    return out


def ap_values(spec: dict, sensor: dict) -> dict:
    """Rule APs over one tick's sensor_eval -- the evaluator's rule, no builtins."""
    out = {}
    for ap, desc in spec["atomic_propositions"].items():
        rule = spec_contract.rule_of(desc)
        out[ap] = bool(eval(rule, {"__builtins__": {}}, dict(sensor)))  # noqa: S307
    return out


def make_monitor(spec: dict):
    """The real engine (needs spot): property formulas, then named failure modes."""
    from skill_monitor.core.automata import FailureModeInfo, MultiMonitor
    fms = spec.get("named_failure_modes", [])
    return MultiMonitor(
        [f["formula"] for f in spec["ltl_formulas"]] + [m["formula"] for m in fms],
        names=[f["name"] for f in spec["ltl_formulas"]] + [m["name"] for m in fms],
        failure_modes=[None] * len(spec["ltl_formulas"]) + [
            FailureModeInfo(name=m["name"], fault_category=m["fault_category"],
                            description=m.get("description", "")) for m in fms])


def run(evts, spec: dict, monitor, adapter=None, horizon_s=HORIZON_S, trace=None) -> dict:
    """Tick the monitor over one episode. `monitor.step(aps) -> {name: status}`.

    `trace`, if a list, gets one row per tick: t, sensor values, APs, statuses."""
    adapter = adapter or adapter_spec.load(ADAPTER)
    adapter.reset()
    state = adapter_spec.SensorState(adapter)
    now = [0.0]
    fresh = Freshness([s.id for s in adapter.sources], stale_after=FRESH_S,
                      clock=lambda: now[0])
    for s in adapter.sources:   # a source gets the same window for its FIRST message
        fresh.stamp(s.id)
    failure_names = {m["name"] for m in spec.get("named_failure_modes", [])}
    dt = 1.0 / adapter.tick_hz
    first_violation, aps, i, k = {}, {}, 0, 0
    while k * dt <= horizon_s + 1e-9:
        t = k * dt
        while i < len(evts) and evts[i][0] <= t:
            now[0] = evts[i][0]
            state.update(evts[i][1], evts[i][2])
            fresh.stamp(evts[i][1])
            i += 1
        now[0] = t
        sensor = state.tick(t)
        sensor.update(adapter.freshness_keys(fresh.stale_sources()))
        aps = ap_values(spec, sensor)
        statuses = {n: getattr(s, "name", s) for n, s in monitor.step(aps).items()}
        for name, status in statuses.items():
            if status == "VIOLATED":
                first_violation.setdefault(name, round(t, 2))
        if trace is not None:
            trace.append({"t": round(t, 2), "sensor": sensor, "aps": aps, "status": statuses})
        k += 1
    faults = {n: t for n, t in first_violation.items() if n in failure_names}
    held = bool(eval(spec["horizon_success"]["condition"], {"__builtins__": {}}, aps))
    if faults:
        first = min(faults, key=faults.get)
        verdict, cause, t_detect = "FAILURE", first, faults[first]
    elif held:
        verdict, cause, t_detect = "SUCCESS", "", None
    else:
        verdict, cause, t_detect = "FAILURE", "not_held_at_end", round(horizon_s, 2)
    return {"verdict": verdict, "cause": cause, "t_detect": t_detect,
            "faults": faults, "properties_violated": sorted(set(first_violation) - set(faults))}


# ------------------------------------------------------------------------- eval

def episode_dirs(root) -> list:
    return sorted(p for p in Path(root).rglob("ep_*") if (p / "steps.jsonl").exists())


def labels(root) -> dict:
    """Ground truth by episode path suffix, from the dataset's failed_episodes.csv."""
    out = {}
    for name in ("failed_episodes.csv",):
        p = Path(root) / name
        if p.exists():
            for r in csv.DictReader(open(p, encoding="utf-8")):
                out[r["path"].split("/", 1)[1]] = r
    return out


#: Which monitor causes count as agreeing with each dataset reason.
#: Raw topics only: nothing here sees the bottle yet, so `bottle_fallen` has no cause
#: that agrees with it until camera perception lands.
AGREES = {
    "bottle_fallen": set(),
    "controller_stopped": {"sensors_silent", "camera_silent"},
    "tracking_blocked": {"sensors_silent", "camera_silent"},
    "recorder_closed": {"sensors_silent", "camera_silent"},
    "time_limit": {"not_held_at_end"},
}


def trace_name(rel: str) -> str:
    """One flat file per episode: its path with `/` -> `__`."""
    return rel.replace("/", "__") + ".json"


def evaluate(root, out_csv=None, make=make_monitor, spec=None, trace_dir=None) -> list:
    """`trace_dir`: also write each episode's per-tick trace there, for the viewer."""
    spec = spec or json.load(open(SPEC, encoding="utf-8"))
    truth = labels(root)
    rows = []
    for ep in episode_dirs(root):
        rel = str(ep.relative_to(root))
        lab = truth.get(rel, {})
        evts = events(ep)
        trace = [] if trace_dir else None
        res = run(evts, spec, make(spec), trace=trace)
        if trace_dir:
            Path(trace_dir).mkdir(parents=True, exist_ok=True)
            frames = [[t, str(Path(p["file"]).relative_to(root))]
                      for t, sid, p in evts if sid == "camera"]
            with open(Path(trace_dir) / trace_name(rel), "w", encoding="utf-8") as f:
                json.dump({"episode": rel, "result": res, "label": lab,
                           "frames": frames, "ticks": trace}, f)
        reason = lab.get("reason", "")
        rows.append({
            "episode": rel, "label_success": lab.get("success", ""), "label_reason": reason,
            "manual_reject": lab.get("manual_reject", ""), "label_seconds": lab.get("seconds", ""),
            "verdict": res["verdict"], "cause": res["cause"], "t_detect": res["t_detect"],
            "agrees": res["cause"] in AGREES.get(reason, set()),
            "faults": json.dumps(res["faults"]),
        })
    if out_csv:
        with open(out_csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    return rows


def summary(rows) -> str:
    from collections import Counter
    failed = [r for r in rows if r["label_success"] == "False"]
    caught = [r for r in failed if r["verdict"] == "FAILURE"]
    agree = [r for r in failed if r["agrees"]]
    lines = [f"episodes {len(rows)}, labelled failed {len(failed)}",
             f"detected as failure {len(caught)}/{len(failed)}",
             f"cause agrees with label {len(agree)}/{len(failed)}"]
    rej = [r for r in rows if r["manual_reject"] not in ("", "False")]
    if rej:
        lines.append(f"manual rejects flagged {sum(r['verdict'] == 'FAILURE' for r in rej)}/{len(rej)}")
    lines.append("label_reason -> monitor cause:")
    for (a, b), n in sorted(Counter((r["label_reason"], r["cause"]) for r in failed).items()):
        lines.append(f"  {a:20s} -> {b or 'SUCCESS':22s} {n}")
    return "\n".join(lines)


# ------------------------------------------------------------------------- play

def to_ros(sid: str, msg: dict, stamp):
    """The dict `raw_messages` built -> the ROS message the adapter's topic carries."""
    from geometry_msgs.msg import Point, Pose, PoseStamped, Quaternion, Vector3, Vector3Stamped
    from sensor_msgs.msg import CompressedImage, JointState
    from std_msgs.msg import Float32MultiArray
    if sid in ("joints", "hands"):
        out = JointState(position=[float(x) for x in msg["position"]],
                         velocity=[float(x) for x in msg.get("velocity", [])])
    elif sid == "imu":
        out = Vector3Stamped(vector=Vector3(**msg["vector"]))
    elif sid == "odom":
        p = msg["pose"]
        out = PoseStamped(pose=Pose(position=Point(**p["position"]),
                                    orientation=Quaternion(**p["orientation"])))
    elif sid == "contacts":
        return Float32MultiArray(data=[float(x) for x in msg["data"]])
    elif sid == "camera":
        out = CompressedImage(format="jpeg")
        out.data = Path(msg["file"]).read_bytes()
    else:
        raise ValueError(f"no ROS type for source {sid!r}")
    out.header.stamp = stamp
    out.header.frame_id = {"odom": "world", "imu": "pelvis", "camera": "head_camera"}.get(sid, "")
    return out


def play(ep_dir, rate=1.0):  # pragma: no cover - needs a ROS graph
    """Publish an episode on the adapter's raw topics at recorded (sim) pace.

    It also plays the part of the skill runner for a passive monitor: `reset` once every
    topic has delivered its first message (the episode starts, all sources fresh --
    the same start the in-process `run` gives), and `pause` at the 25 s horizon the
    skill description states, so a recording that ends before then still goes quiet
    in front of the monitor, and one that ran the full time does not."""
    import time

    import rclpy
    from std_msgs.msg import String

    from skill_monitor.core import api
    adapter = adapter_spec.load(ADAPTER)
    topic = {s.id: s.topic for s in adapter.sources}
    rclpy.init()
    node = rclpy.create_node("episode_player")
    cmd = node.create_publisher(String, api.COMMAND, 10)

    def command(name):
        cmd.publish(String(data=json.dumps(api.build_command(command=name))))
        node.get_logger().info(f"{name} -> {api.COMMAND}")

    pubs, started = {}, False
    evts = events(ep_dir)
    start = time.monotonic()
    for t, sid, msg in evts:
        time.sleep(max(0.0, t / rate - (time.monotonic() - start)))
        out = to_ros(sid, msg, node.get_clock().now().to_msg())
        if sid not in pubs:
            pubs[sid] = node.create_publisher(type(out), topic[sid], 10)
            time.sleep(0.05)                          # let discovery match it
        pubs[sid].publish(out)
        if not started and len(pubs) == len(topic):
            command("reset")
            started = True
    node.get_logger().info(f"recording ended at {evts[-1][0]:.1f} s: {ep_dir}")
    time.sleep(max(0.0, HORIZON_S / rate - (time.monotonic() - start)))
    command("pause")
    time.sleep(0.5)
    node.destroy_node()
    rclpy.shutdown()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("eval")
    e.add_argument("root")
    e.add_argument("--out")
    e.add_argument("--traces", help="directory for per-episode traces (the viewer reads them)")
    p = sub.add_parser("play")
    p.add_argument("ep_dir")
    p.add_argument("--rate", type=float, default=1.0)
    a = ap.parse_args(argv)
    if a.cmd == "eval":
        print(summary(evaluate(a.root, a.out, trace_dir=a.traces)))
    else:
        play(a.ep_dir, a.rate)
    return 0


if __name__ == "__main__":
    sys.exit(main())

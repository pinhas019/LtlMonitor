"""Recorded episodes as topics, and the monitor run over them.

The monitor sees an episode exactly as a subscriber would: the 50 Hz state records
arrive on the state topic and the camera frames on the image topic, each at the
time it was received. It knows the skill only through its spec and the robot only
through its adapter; the episode's outcome labels are never shown to it, so they
stay ground truth.

    python3 -m skill_monitor.sim.episodes eval <dataset_dir> [--out results.csv] [--traces DIR]
    python3 -m skill_monitor.sim.viewer <dataset_dir> --results results.csv --traces DIR
    python3 -m skill_monitor.sim.episodes play <ep_dir>          # live, needs rclpy

`eval` needs spot (the monitor image); `play` needs rclpy. Everything else here is
pure Python and is tested with an injected monitor.

ponytail: freshness here is the monitor's own view, from the adapter's source
clocks (backend.adapters.base.Freshness, one window for all sources). The live
evaluator reports staleness as `__stale__` instead; fold that into SensorState if
the two ever have to agree tick for tick.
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
#: time, so the monitor keeps ticking to 25 s even when the topics stop earlier.
HORIZON_S = 25.0
FRESH_S = 1.0


def events(ep_dir) -> list:
    """(t, source_id, payload) in arrival order; t in SIM seconds from the first record.

    Sim time, not wall: the episode's 25 s and the dataset's `seconds` are sim time,
    and wall time drifts from it by up to 4 s in this data. Frames carry only wall
    stamps, so each is placed at the sim time of the last state record written at or
    before it arrived."""
    ep = Path(ep_dir)
    state = [json.loads(line) for line in open(ep / "steps.jsonl", encoding="utf-8") if line.strip()]
    if not state:
        return []
    s0 = state[0]["sim_time"]
    out = [(r["sim_time"] - s0, "state", r) for r in state]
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
        stale = set(fresh.stale_sources())
        for s in adapter.sources:
            sensor[f"{s.id}_fresh"] = s.id not in stale
        aps = ap_values(spec, sensor)
        statuses = {n: getattr(s, "name", s) for n, s in monitor.step(aps).items()}
        for name, status in statuses.items():
            if status == "VIOLATED":
                first_violation.setdefault(name, round(t, 2))
        if trace is not None:
            trace.append({"t": round(t, 2), "sensor": sensor, "aps": aps, "status": statuses})
        k += 1
    faults = {n: t for n, t in first_violation.items() if n in failure_names}
    held = bool(eval(spec["terminal_success"]["condition"], {"__builtins__": {}}, aps))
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
AGREES = {
    "bottle_fallen": {"bottle_knocked_over", "bottle_fell", "dropped_in_air", "bottle_pushed_away"},
    "controller_stopped": {"stack_silent", "camera_silent", "policy_stale"},
    "tracking_blocked": {"stack_silent", "camera_silent", "policy_stale"},
    "recorder_closed": {"stack_silent", "camera_silent"},
    "time_limit": {"not_held_at_end", "dropped_in_air", "bottle_pushed_away"},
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

def play(ep_dir, rate=1.0):  # pragma: no cover - needs a ROS graph
    """Publish an episode on the adapter's topics at recorded pace, for the console."""
    import time

    import rclpy
    from sensor_msgs.msg import CompressedImage
    from std_msgs.msg import String
    adapter = adapter_spec.load(ADAPTER)
    topic = {s.id: s.topic for s in adapter.sources}
    rclpy.init()
    node = rclpy.create_node("episode_player")
    pubs = {"state": node.create_publisher(String, topic["state"], 10),
            "camera": node.create_publisher(CompressedImage, topic["camera"], 10)}
    start = time.monotonic()
    for t, sid, payload in events(ep_dir):
        time.sleep(max(0.0, t / rate - (time.monotonic() - start)))
        if sid == "state":
            pubs[sid].publish(String(data=json.dumps(payload)))
        else:
            msg = CompressedImage(format="jpeg")
            msg.data = Path(payload["file"]).read_bytes()
            pubs[sid].publish(msg)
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

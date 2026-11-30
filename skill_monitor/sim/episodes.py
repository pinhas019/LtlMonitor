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
from skill_monitor.core import adapter_spec, phase_machine, spec_contract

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
        if rule is None:            # a camera/LLM AP: not computed here (see core/llm_prompt)
            continue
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


def _rounded(v):
    """A message for the trace: floats to 4 places, so 250 ticks of joint states stay small."""
    if isinstance(v, float):
        return round(v, 4)
    if isinstance(v, dict):
        return {k: _rounded(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_rounded(x) for x in v]
    return v


def make_combined(spec: dict):
    """The product automaton of the whole spec -- every formula and failure mode in one
    conjunction, as `monitor_node` builds and prints it at start-up (needs spot)."""
    from skill_monitor.core.automata import LTLMonitor
    fs = [f["formula"] for f in spec["ltl_formulas"]] + \
         [m["formula"] for m in spec.get("named_failure_modes", [])]
    return LTLMonitor(" && ".join(f"({f})" for f in fs), name="CombinedSkillSpec")


def run(evts, spec: dict, monitor, adapter=None, horizon_s=HORIZON_S, trace=None,
        combined=None) -> dict:
    """Tick the monitor over one episode. `monitor.step(aps) -> {name: status}`.

    Per tick: fold the messages that arrived, close the adapter's window, evaluate the
    APs, step every automaton AND the spec's phase machine (`core.phase_machine`, the
    one the live monitor steps). Phase faults count as failures, as they do live.

    `trace`, if a list, gets one row per tick: t, phase, verdict, sensor values, APs,
    each formula's status and automaton state, the product automaton's state when
    `combined` is given, and each raw topic's last message, age and message count --
    what the viewer draws."""
    adapter = adapter or adapter_spec.load(ADAPTER)
    adapter.reset()
    state = adapter_spec.SensorState(adapter)
    now = [0.0]
    fresh = Freshness([s.id for s in adapter.sources], stale_after=FRESH_S,
                      clock=lambda: now[0])
    for s in adapter.sources:   # a source gets the same window for its FIRST message
        fresh.stamp(s.id)
    phases = phase_machine.PhaseMachine()
    failure_names = {m["name"] for m in spec.get("named_failure_modes", [])}
    dt = 1.0 / adapter.tick_hz
    first_violation, phase_faults, aps, i, k = {}, {}, {}, 0, 0
    last_msg, last_t, count = {}, {}, {}
    while k * dt <= horizon_s + 1e-9:
        t = k * dt
        n = dict.fromkeys(last_t, 0)
        while i < len(evts) and evts[i][0] <= t:
            et, sid, msg = evts[i]
            now[0] = et
            state.update(sid, msg)
            fresh.stamp(sid)
            last_msg[sid], last_t[sid] = msg, et
            n[sid] = n.get(sid, 0) + 1
            count[sid] = count.get(sid, 0) + 1
            i += 1
        now[0] = t
        sensor = state.tick(t)
        sensor.update(adapter.freshness_keys(fresh.stale_sources()))
        aps = ap_values(spec, sensor)
        statuses = {n_: getattr(s_, "name", s_) for n_, s_ in monitor.step(aps).items()}
        for name, status in statuses.items():
            if status == "VIOLATED":
                first_violation.setdefault(name, round(t, 2))
        if combined is not None:
            combined.step(aps)
        phase, fault = phases.step(spec.get("execution_phases"), aps)
        if fault:
            phase_faults.setdefault(fault["name"], round(t, 2))
        if trace is not None:
            automata = {m.name: m.current_state for m in getattr(monitor, "monitors", [])}
            ex = spec.get("execution_phases") or []
            violated = any(v == "VIOLATED" for v in statuses.values()) or bool(phase_faults)
            trace.append({
                "t": round(t, 2), "sensor": sensor, "aps": aps, "status": statuses,
                "automata": automata,
                "combined": None if combined is None else
                            {"state": combined.current_state, "status": combined.status.name},
                "verdict": "VIOLATED" if violated else
                           "SATISFIED" if statuses and all(v == "ACCEPTED" for v in statuses.values())
                           else "UNDECIDED",
                "phase": {"name": phase, "index": phases.idx, "steps": phases.step_count,
                          "max_steps": (ex[phases.idx].get("timing_bounds") or {}).get("max_steps")
                          if 0 <= phases.idx < len(ex) else None,
                          "progress_misses": phases.violation_count,
                          "fault": fault and fault["reason"]},
                "faults": dict(phase_faults),
                "topics": {sid: {"n": n.get(sid, 0), "total": count[sid],
                                 "age_s": round(t - last_t[sid], 2),
                                 "msg": (Path(last_msg[sid]["file"]).name if sid == "camera"
                                         else _rounded(last_msg[sid]))}
                           for sid in last_t},
            })
        k += 1
    faults = {n_: t_ for n_, t_ in first_violation.items() if n_ in failure_names}
    faults.update(phase_faults)
    # At the horizon: the spec's horizon_success, else its standard terminal_success.
    # An AP the condition reads that has no value counts as not held.
    end = (spec.get("horizon_success") or spec.get("terminal_success") or {}).get("condition", "False")
    try:
        held = bool(eval(phase_machine.sanitize_condition(end), {"__builtins__": {}}, aps))
    except Exception:
        held = False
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


#: Which monitor causes count as agreeing with each dataset reason. Written by hand
#: after the label counts were seen. Raw topics only: the bottle itself is not seen yet,
#: so a fall agrees only through its consequence on the contact sensors -- the Hold
#: phase's grasp going away (`phase:Hold:progress`).
AGREES = {
    "bottle_fallen": {"phase:Hold:progress"},
    "controller_stopped": {"sensors_silent", "camera_silent"},
    "tracking_blocked": {"sensors_silent", "camera_silent"},
    "recorder_closed": {"sensors_silent", "camera_silent"},
    "time_limit": {"not_held_at_end", "phase:Reach:timeout", "phase:Hold:progress"},
}


def trace_name(rel: str) -> str:
    """One flat file per episode: its path with `/` -> `__`."""
    return rel.replace("/", "__") + ".json"


SCHEME = SPEC.parent / "descriptions" / "g1_sim_sensors.json"
# The skill owner's text the spec was written from (by hand here; describer/ generates).
DESCRIPTION = SPEC.parent / "descriptions" / "g1_bottle_grab.md"


def write_context(trace_dir, spec: dict, monitor, combined=None) -> None:
    """`monitor.json` beside the traces: what every episode was judged against -- the
    spec, each formula's automaton graph (from Spot, when the monitor has one), the
    adapter and the sensor scheme. The viewer draws its Spec, Monitor and Topics panes
    from it."""
    graphs = monitor.graphs() if hasattr(monitor, "graphs") else []
    adapter = adapter_spec.load(ADAPTER)
    Path(trace_dir).mkdir(parents=True, exist_ok=True)
    with open(Path(trace_dir) / "monitor.json", "w", encoding="utf-8") as f:
        json.dump({"spec": spec, "automata": graphs,
                   "combined": combined.graph() if combined is not None else None,
                   "adapter": adapter.manifest(),
                   "scheme": json.load(open(SCHEME, encoding="utf-8")),
                   "horizon_s": HORIZON_S, "fresh_s": FRESH_S}, f, indent=1, default=str)


def evaluate(root, out_csv=None, make=make_monitor, spec=None, trace_dir=None) -> list:
    """`trace_dir`: also write each episode's per-tick trace there, for the viewer."""
    own_spec = spec is None
    spec = spec or json.load(open(SPEC, encoding="utf-8"))
    truth = labels(root)
    rows = []
    if trace_dir:
        write_context(trace_dir, spec, make(spec),
                      make_combined(spec) if make is make_monitor else None)
    for ep in episode_dirs(root):
        rel = str(ep.relative_to(root))
        lab = truth.get(rel, {})
        evts = events(ep)
        trace = [] if trace_dir else None
        res = run(evts, spec, make(spec), trace=trace,
                  combined=make_combined(spec) if trace_dir and make is make_monitor else None)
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
            # AGREES is keyed by the hand-written spec's fault names; another spec's
            # causes are not judged ("") rather than all counted as disagreeing.
            "agrees": res["cause"] in AGREES.get(reason, set()) if own_spec else "",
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
             f"cause agrees with label {len(agree)}/{len(failed)}"
             if any(r["agrees"] != "" for r in failed) else "cause agreement: not judged (no map for this spec)"]
    rej = [r for r in rows if r["manual_reject"] not in ("", "False")]
    if rej:
        lines.append(f"manual rejects flagged {sum(r['verdict'] == 'FAILURE' for r in rej)}/{len(rej)}")
    lines.append("label_reason -> monitor cause:")
    for (a, b), n in sorted(Counter((r["label_reason"], r["cause"]) for r in failed).items()):
        lines.append(f"  {a:20s} -> {b or 'SUCCESS':22s} {n}")
    return "\n".join(lines)


def metrics(rows) -> dict:
    """The monitor's episode verdict against ground truth, failure = the positive class.

    Ground truth is the dataset's `label_success`; rows without one are left out and
    counted. With no ground-truth successes there are no negatives, so FP is 0 by
    construction and precision/F1 are upper bounds -- `warning` says so.
    """
    from statistics import median
    gt = [r for r in rows if str(r["label_success"]) in ("True", "False")]
    cell = {"tp": [], "fp": [], "fn": [], "tn": []}
    for r in gt:
        fail, flagged = str(r["label_success"]) == "False", r["verdict"] == "FAILURE"
        cell[("t" if fail == flagged else "f") + ("p" if flagged else "n")].append(r["episode"])
    tp, fp, fn, tn = (len(cell[k]) for k in ("tp", "fp", "fn", "tn"))
    p = tp / (tp + fp) if tp + fp else None
    rc = tp / (tp + fn) if tp + fn else None
    f1 = 2 * p * rc / (p + rc) if p and rc else (0.0 if p is not None and rc is not None else None)
    caught = [r for r in gt if r["episode"] in set(cell["tp"])]
    judged = [r for r in caught if str(r["agrees"]) in ("True", "False")]
    lead = [float(r["label_seconds"]) - float(r["t_detect"]) for r in caught
            if str(r["label_seconds"]) not in ("", "None") and str(r["t_detect"]) not in ("", "None")]
    confusion: dict = {}
    for r in gt:
        if str(r["label_success"]) == "False":
            row = confusion.setdefault(r["label_reason"], {})
            row[r["cause"] or "SUCCESS"] = row.get(r["cause"] or "SUCCESS", 0) + 1
    rej = [r for r in gt if str(r["manual_reject"]) not in ("", "False")]
    return {
        "episodes": len(rows), "with_ground_truth": len(gt),
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": p, "recall": rc, "f1": f1,
        "accuracy": (tp + tn) / len(gt) if gt else None,
        "cause_agrees": sum(str(r["agrees"]) == "True" for r in judged), "caught": len(caught),
        "cause_judged": len(judged),
        "lead_s_median": median(lead) if lead else None,
        "manual_rejects": len(rej), "manual_rejects_flagged": sum(r["verdict"] == "FAILURE" for r in rej),
        "confusion": confusion, "missed": cell["fn"], "false_alarms": cell["fp"],
        "warning": None if tn + fp else
            "No ground-truth successes: there are no negatives, so false alarms cannot occur "
            "and precision and F1 are upper bounds. Add the successful episodes to measure them.",
    }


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


class AwaitingReply(RuntimeError):
    pass


def file_model(d: Path):
    """An `llm` whose N-th call writes d/prompt_N.txt and returns d/reply_N.json, or
    stops with AwaitingReply if that reply is not there yet. Re-running replays the
    replies already given, so the generate -> repair loop resumes where it stopped.
    ponytail: out-of-band model, for a model with no HTTP endpoint here."""
    d.mkdir(parents=True, exist_ok=True)
    n = [0]

    def llm(_u, _m, prompt):
        n[0] += 1
        (d / f"prompt_{n[0]}.txt").write_text(prompt, encoding="utf-8")
        reply = d / f"reply_{n[0]}.json"
        if not reply.exists():
            raise AwaitingReply(f"answer {d / f'prompt_{n[0]}.txt'} into {reply}")
        return json.loads(reply.read_text(encoding="utf-8"))
    return llm


def generate_spec(api_url: str, model: str, out, llm=None) -> dict:
    """Send the spec-generation prompt for DESCRIPTION over the adapter's keys, and record
    every prompt and the model's reply (and repair rounds) to `out` for the viewer.
    `llm(api_url, model, prompt) -> dict` is injectable; default describer.query_llm."""
    import datetime
    from skill_monitor.describer import generate_formulas as gf
    attempts: list = []

    def recording(u, m, prompt):
        a = {"prompt": prompt}
        attempts.append(a)
        try:
            a["reply"] = (llm or gf.query_llm)(u, m, prompt)
        except SystemExit as exc:        # query_llm exits on a failed call
            raise RuntimeError(f"LLM call to {u} failed") from exc
        except AwaitingReply as exc:     # generate() swallows Exception; re-raised below
            a["awaiting"] = str(exc)
            raise
        return a["reply"]

    hand = json.load(open(SPEC, encoding="utf-8"))
    spec, problems = gf.generate(DESCRIPTION.read_text(encoding="utf-8"),
                                 adapter_spec.load(ADAPTER).manifest()["schema"],
                                 api_url, model, llm=recording)
    if attempts and "awaiting" in attempts[-1]:
        raise AwaitingReply(attempts[-1]["awaiting"])
    gen_aps, hand_aps = set(spec.get("atomic_propositions", {})), set(hand["atomic_propositions"])
    rec = {"api_url": api_url, "model": model,
           "at": datetime.datetime.now().isoformat(timespec="seconds"),
           "attempts": attempts, "spec": spec, "problems": problems,
           "aps": {"both": sorted(gen_aps & hand_aps), "generated_only": sorted(gen_aps - hand_aps),
                   "hand_only": sorted(hand_aps - gen_aps),
                   # same "True when" rule under different names, e.g. grasp_contact ~ grasped
                   "same_rule": sorted([g, h] for g in gen_aps for h in hand_aps
                                       if spec_contract.rule_of(spec["atomic_propositions"][g])
                                       == spec_contract.rule_of(hand["atomic_propositions"][h])
                                       is not None)}}
    Path(out).write_text(json.dumps(rec, indent=1), encoding="utf-8")
    return rec


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("eval")
    e.add_argument("root")
    e.add_argument("--out")
    e.add_argument("--traces", help="directory for per-episode traces (the viewer reads them)")
    e.add_argument("--spec", help="spec JSON to judge by (default: the hand-written one), "
                                  "or a genspec record (its `spec`)")
    p = sub.add_parser("play")
    p.add_argument("ep_dir")
    p.add_argument("--rate", type=float, default=1.0)
    g = sub.add_parser("genspec", help="send the spec-generation prompt, record the reply")
    g.add_argument("--model", required=True)
    g.add_argument("--api-url", default="https://api.openai.com/v1")
    g.add_argument("--out", required=True, help="e.g. <traces>/spec_generation.json")
    g.add_argument("--replies", help="file model: prompt_N.txt out, reply_N.json in (a model "
                                     "answered out of band, e.g. a Claude subagent)")
    a = ap.parse_args(argv)
    if a.cmd == "genspec":
        llm = file_model(Path(a.replies)) if a.replies else None
        try:
            rec = generate_spec(a.api_url, a.model, a.out, llm=llm)
        except AwaitingReply as exc:
            print(exc)
            return 3
        print(f"{len(rec['attempts'])} call(s); problems left: {rec['problems'] or 'none'}")
    elif a.cmd == "eval":
        spec = None
        if a.spec:
            spec = json.load(open(a.spec, encoding="utf-8"))
            spec = spec.get("spec", spec) if "attempts" in spec else spec
        print(summary(evaluate(a.root, a.out, spec=spec, trace_dir=a.traces)))
    else:
        play(a.ep_dir, a.rate)
    return 0


if __name__ == "__main__":
    sys.exit(main())

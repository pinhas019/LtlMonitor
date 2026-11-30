"""The G1 bottle-grab chain: sensor scheme -> adapter -> spec -> monitor over an episode.

No ROS, no spot: the episode is synthesised in tmp_path and the monitor is a tiny
G(...)-only stand-in, so what is tested is the plumbing and the spec's rules, not
Spot. The real-engine run over the dataset is `skill_monitor.sim.episodes eval`.
"""

import json
import math

import pytest
from pathlib import Path

from skill_monitor.core import adapter_spec, manifest, spec_contract
from skill_monitor.sim import episodes

ROOT = Path(__file__).resolve().parent.parent / "skill_monitor"
SCHEME = json.load(open(ROOT / "specs" / "descriptions" / "g1_sim_sensors.json", encoding="utf-8"))
SPEC = json.load(open(episodes.SPEC, encoding="utf-8"))


def test_adapter_reads_only_what_the_scheme_declares():
    topics = {t["topic"]: t for t in SCHEME["topics"]}
    adapter = adapter_spec.load(episodes.ADAPTER)
    for src in adapter.sources:
        assert src.topic in topics, src.topic
        assert src.type == topics[src.topic]["type"]
        fields = topics[src.topic]["fields"]
        for step in src.steps:
            if step.field:
                assert step.field.split(".")[0] in fields, (src.topic, step.field)


def test_spec_is_executable_against_the_adapter():
    keys = adapter_spec.load(episodes.ADAPTER).keys()
    assert spec_contract.validate(SPEC, keys) == []
    assert manifest.fault_category_problems(SPEC) == []


def test_new_extractors():
    ex = adapter_spec.EXTRACTORS
    assert ex["index"](i=2)([1, 2, 3]) == 3 and ex["index"](i=5)([1]) is None
    assert ex["count_above"](above=0.3)([0.0, 0.31, 5.0, 0.3]) == 2
    yaw_only = [0, 0, 0, math.cos(0.5), 0, 0, math.sin(0.5)]
    on_side = [0, 0, 0, math.cos(math.pi / 4), math.sin(math.pi / 4), 0, 0]
    assert abs(ex["pose7_tilt"]()(yaw_only)) < 1e-9
    assert abs(ex["pose7_tilt"]()(on_side) - math.pi / 2) < 1e-9
    d = ex["delta_from_first"](axes=[0, 1])
    assert d([1, 1, 0]) == 0.0 and d([4, 5, 0]) == 5.0
    d.state.reset()
    assert d([4, 5, 0]) == 0.0


class GOnly:
    """Stand-in engine: G(expr) formulas go VIOLATED, stickily, once expr is false."""

    def __init__(self, spec):
        fs = spec["ltl_formulas"] + spec["named_failure_modes"]
        self.f = {f["name"]: f["formula"] for f in fs}
        self.bad = set()

    def step(self, aps):
        out = {}
        for name, f in self.f.items():
            if f.startswith("G(") and name not in self.bad:
                expr = f[2:-1].replace("&&", " and ").replace("!", " not ")
                if not eval(expr, {"__builtins__": {}}, aps):
                    self.bad.add(name)
            out[name] = "VIOLATED" if name in self.bad else "INCONCLUSIVE"
        return out


#: Wall time runs 20 % fast against sim time, as it drifts in the real data: every
#: time asserted below is SIM time, which is what the labels and the 25 s mean.
DRIFT = 1.2

#: Fields the recordings hold that must never reach a topic: simulator ground truth and
#: the stack's own outputs. Each gets a sentinel value the tests look for downstream.
FORBIDDEN = ("bottle", "controller_mode", "vla_age_s", "vla_token", "vla_frame",
             "vla_hands", "rl", "rl_step", "sonic_target", "arm_offset", "hand_cmd")
SENTINEL = 987654.321


def _record(t, grasp=False, fallen=False):
    r = {"wall": 1000.0 + DRIFT * t, "sim_time": t,
         "body_q": [0.1] * 29, "body_dq": [0.0] * 29,
         "hand_q": {"left": [0.0] * 7, "right": [0.5] * 7},
         "root": [0, 0, 0.3 if fallen else 0.78, 1, 0, 0, 0],
         "projected_gravity": [0, 0, -0.2 if fallen else -1],
         "contact_forces": [0, 5, 5, 0, 0, 0] if grasp else [0] * 6}
    for k in FORBIDDEN:
        r[k] = SENTINEL
    return r


def _episode(tmp_path, seconds=25.0, grasp_at=None, fall_at=None, cam=True):
    """A 50 Hz episode, optionally grasping (contacts) or falling (odom + IMU)."""
    ep = tmp_path / "ep_0001"
    (ep / "frames").mkdir(parents=True)
    with open(ep / "steps.jsonl", "w", encoding="utf-8") as f:
        for k in range(int(seconds * 50)):
            t = k / 50
            f.write(json.dumps(_record(t, grasp=grasp_at is not None and t >= grasp_at,
                                       fallen=fall_at is not None and t >= fall_at)) + "\n")
    with open(ep / "frames.jsonl", "w", encoding="utf-8") as f:
        for k in range(int(seconds * 5) if cam else 0):
            f.write(json.dumps({"file": f"{k:06d}.jpg",
                                "received_wall": 1000.0 + DRIFT * (0.05 + k / 5)}) + "\n")
    return ep


def _run(ep):
    return episodes.run(episodes.events(ep), SPEC, GOnly(SPEC))


def test_no_ground_truth_or_stack_output_reaches_a_topic(tmp_path):
    evts = episodes.events(_episode(tmp_path, seconds=1.0, grasp_at=0.5))
    assert str(SENTINEL) not in json.dumps([e[2] for e in evts])
    assert {e[1] for e in evts} == {s.id for s in adapter_spec.load(episodes.ADAPTER).sources}


def test_adapter_and_spec_read_no_forbidden_field():
    """What is READ, not what is mentioned: the adapter's field paths and the spec's
    rules. A camera AP may talk about the bottle -- it is answered from the image."""
    import re
    adapter = adapter_spec.load(episodes.ADAPTER)
    fields = {step.field.split(".")[0] for src in adapter.sources for step in src.steps if step.field}
    rules = " ".join(spec_contract.rule_of(d) or "" for d in SPEC["atomic_propositions"].values())
    names = set(re.findall(r"[A-Za-z_]+", rules)) | fields
    assert not names & set(FORBIDDEN), names & set(FORBIDDEN)
    assert set(SCHEME["withheld"]) >= set(FORBIDDEN)
    assert not set(SCHEME["withheld"]) & {t["topic"] for t in SCHEME["topics"]}


def test_camera_aps_are_prompted_never_computed_from_sensors():
    from skill_monitor.core import llm_prompt
    assert llm_prompt.rule_less_aps(SPEC) == SPEC["vision_aps"]
    assert not set(SPEC["vision_aps"]) & set(episodes.ap_values(SPEC, {
        k: 0 for k in adapter_spec.load(episodes.ADAPTER).keys()}))
    req = llm_prompt.vision_request(SPEC, "Hold", "data:image/jpeg;base64,AAAA", "m")
    schema = req["response_format"]["json_schema"]["schema"]
    assert schema["required"] == SPEC["vision_aps"] and not schema["additionalProperties"]
    text = req["messages"][1]["content"][0]["text"]
    assert all(SPEC["atomic_propositions"][ap] in text for ap in SPEC["vision_aps"])
    assert llm_prompt.parse_vision_answer(
        {"bottle_visible": "true", "bottle_upright": "cannot_tell", "bottle_in_hand": "no"},
        SPEC["vision_aps"]) == ({"bottle_visible": True},
                                ["bottle_upright", "bottle_in_hand", "bottle_lifted"])


def test_held_grasp_is_success(tmp_path):
    r = _run(_episode(tmp_path, grasp_at=3.0))
    assert r["verdict"] == "SUCCESS", r


def test_falling_robot_is_caught_when_it_falls(tmp_path):
    r = _run(_episode(tmp_path, grasp_at=3.0, fall_at=6.0))
    assert r["cause"] == "robot_fell", r
    assert 6.0 <= r["t_detect"] <= 6.2


def test_sensors_going_quiet_are_caught(tmp_path):
    r = _run(_episode(tmp_path, seconds=2.0))
    assert r["cause"] in {"sensors_silent", "camera_silent"}, r
    assert 2.0 < r["t_detect"] <= 2.0 + episodes.FRESH_S + 0.2


def test_never_grasping_fails_at_the_horizon(tmp_path):
    r = _run(_episode(tmp_path))
    # the Reach phase's 250-step bound runs out at the same 25 s the horizon does
    assert (r["verdict"], r["cause"], r["t_detect"]) == ("FAILURE", "phase:Reach:timeout", 25.0)


def test_trace_carries_phase_verdict_and_topics(tmp_path):
    trace = []
    episodes.run(episodes.events(_episode(tmp_path, grasp_at=3.0)), SPEC, GOnly(SPEC), trace=trace)
    at = {row["t"]: row for row in trace}
    assert at[1.0]["phase"]["name"] == "Reach" and at[5.0]["phase"]["name"] == "Hold"
    assert at[5.0]["verdict"] == "UNDECIDED"
    contacts = at[5.0]["topics"]["contacts"]
    assert contacts["n"] == 5 and contacts["msg"]["data"] == [0, 5, 5, 0, 0, 0]
    assert at[5.0]["topics"]["camera"]["msg"].endswith(".jpg")


def test_a_camera_that_never_starts_is_caught(tmp_path):
    r = _run(_episode(tmp_path, grasp_at=3.0, cam=False))
    assert r["cause"] == "camera_silent", r


def test_trace_has_one_row_per_tick_and_marks_the_violation(tmp_path):
    trace = []
    r = episodes.run(episodes.events(_episode(tmp_path, fall_at=6.0)), SPEC, GOnly(SPEC), trace=trace)
    assert len(trace) == int(episodes.HORIZON_S * 10) + 1
    row = next(x for x in trace if x["t"] == r["t_detect"])
    assert row["status"][r["cause"]] == "VIOLATED" and not row["aps"]["upright"]
    json.dumps(trace)   # the viewer reads it as JSON


def test_viewer_serves_only_files_under_its_roots(tmp_path):
    from skill_monitor.frontend.web import page_syntax_problems
    from skill_monitor.sim import viewer
    (tmp_path / "a.jpg").write_bytes(b"x")
    assert viewer.inside(tmp_path, "a.jpg")
    assert viewer.inside(tmp_path / "sub", "../a.jpg") is None
    assert viewer.inside(tmp_path, "/etc/passwd") is None
    assert page_syntax_problems(viewer.PAGE) in ([], ["node is not installed, so the page's JavaScript was not checked"])


def test_live_adapter_writes_the_same_freshness_keys():
    from skill_monitor.backend.adapters.declarative import DeclarativeAdapter
    now = [100.0]
    a = DeclarativeAdapter(episodes.ADAPTER, stale_after=1.0, clock=lambda: now[0])
    a.state.update("imu", {"vector": {"x": 0, "y": 0, "z": -1.0}})
    a._fresh.stamp("imu")
    assert a.get_sensor_eval()["gravity_z"] == -1.0 and a.state.values.get("gravity_z") != -0.5
    a.state.update("imu", {"vector": {"x": 0, "y": 0, "z": -0.5}})
    assert a.get_sensor_eval()["gravity_z"] == -1.0      # not committed until the tick
    a.tick()
    v = a.get_sensor_eval()
    assert v["imu_fresh"] is True and v["camera_fresh"] is False and v["gravity_z"] == -0.5
    now[0] += 2.0
    assert a.get_sensor_eval()["imu_fresh"] is False


def test_viewer_prompts_say_what_would_be_sent(tmp_path):
    from skill_monitor.sim import viewer
    trace = []
    episodes.run(episodes.events(_episode(tmp_path, seconds=2.0, grasp_at=1.0)), SPEC,
                 GOnly(SPEC), trace=trace)
    frames = [[0.0, "ep/frames/000000.jpg"], [1.0, "ep/frames/000005.jpg"]]
    p = viewer.prompts(SPEC, {"ticks": trace, "frames": frames}, 15)
    assert p["text"]["prompt"] is None                     # every needed AP has a rule
    assert set(p["required_aps"]) == {"grasped", "upright", "proprio_live", "camera_live"}
    assert p["vision"]["frame"].endswith("000005.jpg") and p["vision"]["used_by_formulas"] == []
    assert "Current phase (from the robot's own monitor): Hold" in \
        p["vision"]["request"]["messages"][1]["content"][0]["text"]


def test_viewer_shows_the_spec_generation_prompt():
    from skill_monitor.core import adapter_spec
    from skill_monitor.sim import viewer
    p = viewer.spec_prompt(adapter_spec.load(episodes.ADAPTER).manifest())
    assert p["description_file"].endswith("specs/descriptions/g1_bottle_grab.md")
    assert "at least two contact groups" in p["prompt"]        # the owner's text, verbatim
    assert "contact_groups" in p["prompt"] and "camera_fresh" in p["prompt"]  # adapter keys
    assert "contact_groups" in p["schema_keys"]


def test_metrics_score_the_verdict_against_ground_truth():
    def row(ep, success, verdict, reason="bottle_fallen", cause="x", agrees="True"):
        return {"episode": ep, "label_success": success, "label_reason": reason,
                "manual_reject": "", "label_seconds": "8.0", "verdict": verdict,
                "cause": cause if verdict == "FAILURE" else "", "t_detect": "6.0", "agrees": agrees}
    rows = [row("a", "False", "FAILURE"), row("b", "False", "FAILURE", agrees="False"),
            row("c", "False", "SUCCESS"), row("d", "True", "FAILURE"),
            row("e", "True", "SUCCESS"), row("f", "", "FAILURE")]
    m = episodes.metrics(rows)
    assert (m["tp"], m["fp"], m["fn"], m["tn"], m["with_ground_truth"]) == (2, 1, 1, 1, 5)
    assert m["precision"] == m["recall"] == m["f1"] == 2 / 3 and m["warning"] is None
    assert (m["cause_agrees"], m["caught"], m["lead_s_median"]) == (1, 2, 2.0)
    assert m["missed"] == ["c"] and m["false_alarms"] == ["d"]
    only_failures = episodes.metrics(rows[:3])
    assert only_failures["precision"] == 1.0 and only_failures["warning"]


def test_genspec_records_prompt_reply_and_ap_overlap(tmp_path):
    from skill_monitor.core import adapter_spec
    from skill_monitor.sim import viewer
    hand = json.load(open(episodes.SPEC, encoding="utf-8"))
    reply = {k: hand[k] for k in ("skill_name", "description", "atomic_propositions",
                                  "ltl_formulas", "named_failure_modes", "execution_phases",
                                  "terminal_success", "terminal_failure")}
    reply["atomic_propositions"] = {**{k: v for k, v in reply["atomic_propositions"].items()
                                       if k != "camera_live"},
                                    "hand_closed": "True when contact_groups >= 1. Hand shut."}
    seen = []
    out = tmp_path / "spec_generation.json"
    rec = episodes.generate_spec("http://x/v1", "m", out,
                                 llm=lambda u, m, prompt: seen.append(prompt) or json.loads(json.dumps(reply)))
    assert "at least two contact groups" in seen[0] and rec["attempts"][0]["reply"]["skill_name"]
    assert "hand_closed" in rec["aps"]["generated_only"] and "camera_live" in rec["aps"]["hand_only"]
    assert ["grasped", "grasped"] in rec["aps"]["same_rule"]
    p = viewer.spec_prompt(adapter_spec.load(episodes.ADAPTER).manifest(), out)
    assert p["response"]["model"] == "m"


def test_file_model_waits_for_a_reply_then_resumes(tmp_path):
    out, d = tmp_path / "gen.json", tmp_path / "replies"
    with pytest.raises(episodes.AwaitingReply):
        episodes.generate_spec("subagent", "m", out, llm=episodes.file_model(d))
    assert "at least two contact groups" in (d / "prompt_1.txt").read_text(encoding="utf-8") and not out.exists()
    hand = json.load(open(episodes.SPEC, encoding="utf-8"))
    (d / "reply_1.json").write_text(json.dumps(hand), encoding="utf-8")
    rec = episodes.generate_spec("subagent", "m", out, llm=episodes.file_model(d))
    assert out.exists() and rec["attempts"][0]["reply"]["skill_name"] == hand["skill_name"]

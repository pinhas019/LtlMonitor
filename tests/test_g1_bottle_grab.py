"""The G1 bottle-grab chain: sensor scheme -> adapter -> spec -> monitor over an episode.

No ROS, no spot: the episode is synthesised in tmp_path and the monitor is a tiny
G(...)-only stand-in, so what is tested is the plumbing and the spec's rules, not
Spot. The real-engine run over the dataset is `skill_monitor.sim.episodes eval`.
"""

import json
import math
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


def _episode(tmp_path, seconds=25.0, lift=0.0, tip_at=None, grasp_at=None, cam=True):
    """A 50 Hz episode: bottle at z=0.8, optionally grasped+lifted or tipped over."""
    ep = tmp_path / "ep_0001"
    (ep / "frames").mkdir(parents=True)
    with open(ep / "steps.jsonl", "w", encoding="utf-8") as f:
        for k in range(int(seconds * 50)):
            t = k / 50
            q = [1, 0, 0, 0]
            if tip_at is not None and t >= tip_at:
                q = [math.cos(math.pi / 4), math.sin(math.pi / 4), 0, 0]
            grasp = grasp_at is not None and t >= grasp_at
            z = 0.8 + (lift if grasp and t >= grasp_at + 1 else 0.0)
            f.write(json.dumps({
                "wall": 1000.0 + DRIFT * t, "sim_time": t, "bottle": [0.4, 0.0, z] + q,
                "root": [0, 0, 0.78, 1, 0, 0, 0], "projected_gravity": [0, 0, -1],
                "contact_forces": [0, 5, 5, 0, 0, 0] if grasp else [0] * 6,
                "controller_mode": "controller", "vla_age_s": 0.01}) + "\n")
    with open(ep / "frames.jsonl", "w", encoding="utf-8") as f:
        for k in range(int(seconds * 5) if cam else 0):
            f.write(json.dumps({"file": f"{k:06d}.jpg",
                                "received_wall": 1000.0 + DRIFT * (0.05 + k / 5)}) + "\n")
    return ep


def _run(ep):
    return episodes.run(episodes.events(ep), SPEC, GOnly(SPEC))


def test_held_bottle_is_success(tmp_path):
    r = _run(_episode(tmp_path, grasp_at=3.0, lift=0.15))
    assert r["verdict"] == "SUCCESS", r


def test_tipped_bottle_is_caught_when_it_tips(tmp_path):
    r = _run(_episode(tmp_path, tip_at=6.0))
    assert r["cause"] in {"bottle_knocked_over", "bottle_fell"}, r
    assert 6.0 <= r["t_detect"] <= 6.2


def test_stack_going_quiet_is_caught(tmp_path):
    r = _run(_episode(tmp_path, seconds=2.0))
    assert r["cause"] in {"stack_silent", "camera_silent"}, r
    assert 2.0 < r["t_detect"] <= 2.0 + episodes.FRESH_S + 0.2


def test_never_grasping_fails_at_the_horizon(tmp_path):
    r = _run(_episode(tmp_path))
    assert (r["verdict"], r["cause"], r["t_detect"]) == ("FAILURE", "not_held_at_end", 25.0)


def test_a_camera_that_never_starts_is_caught(tmp_path):
    r = _run(_episode(tmp_path, grasp_at=3.0, lift=0.15, cam=False))
    assert r["cause"] == "camera_silent", r


def test_trace_has_one_row_per_tick_and_marks_the_violation(tmp_path):
    trace = []
    r = episodes.run(episodes.events(_episode(tmp_path, tip_at=6.0)), SPEC, GOnly(SPEC), trace=trace)
    assert len(trace) == int(episodes.HORIZON_S * 10) + 1
    row = next(x for x in trace if x["t"] == r["t_detect"])
    assert row["status"][r["cause"]] == "VIOLATED" and row["aps"]["bottle_tipped"]
    json.dumps(trace)   # the viewer reads it as JSON


def test_viewer_serves_only_files_under_its_roots(tmp_path):
    from skill_monitor.frontend.web import page_syntax_problems
    from skill_monitor.sim import viewer
    (tmp_path / "a.jpg").write_bytes(b"x")
    assert viewer.inside(tmp_path, "a.jpg")
    assert viewer.inside(tmp_path / "sub", "../a.jpg") is None
    assert viewer.inside(tmp_path, "/etc/passwd") is None
    assert page_syntax_problems(viewer.PAGE) in ([], ["node is not installed, so the page's JavaScript was not checked"])

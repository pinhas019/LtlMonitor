"""Following a host's skills: discovery, evidence, the spec gate, the director, the spec
sources and the ROS wiring. Everything outside is a fake: no ROS, no model, no network."""

import copy
import io
import json
import urllib.error

import pytest

import ros_stub
from skill_monitor import host_config
from skill_monitor.core import adapter_spec, api, spec_gate
from skill_monitor.core.skill_director import FAILED, GENERATING, READY, SkillDirector, SpecResult
from skill_monitor.core.skill_signals import SkillSignals, visible
from skill_monitor.core.skill_source import SKILL_SOURCES
from skill_monitor.describer.llm_client import LLM_CLIENTS, LlmUnavailable, OpenAiChatClient
from skill_monitor.describer.spec_source import SPEC_SOURCES, GeneratedSpecs, GuidedSpecs, SpecChain

SOURCE_CFG = {"kind": "orchestrator", "catalogue": "/test/catalogue", "state": "/test/state", "handover_s": 0}
LLM_CFG = {"kind": "openai_chat", "url": "https://llm.test/v1", "model": "m1"}


# -- the host's messages, shaped like the ones ReLink latches ---------------------------------

def catalogue(*names):
    text = {"navigate": "walk to a place", "pick_place": "pick up the object"}
    return {"skills": [{"name": n, "description": text.get(n, f"do {n}"), "params": [], "objects": [],
                        "moves_arms": n == "pick_place"} for n in names]}


def state(skill=None, elapsed=1.0, *, steps=None, index=0, views=None, outcome=None, paused=False, recipe="r"):
    steps = steps or ([skill] if skill else [])
    return {"recipe": recipe, "running": skill is not None, "paused": paused, "step_index": index,
            "steps": [{"skill": s, "params": {}, "elapsed_s": elapsed, "cause": "arrived" if i < index else "",
                       "state": "ok" if i < index else "running" if i == index else "pending"}
                      for i, s in enumerate(steps)],
            "outcome": outcome,
            "skills": {n: {"status": s} for n, s in (views or {}).items()}}


def a_source(*names, **injected):
    src = SKILL_SOURCES.create(injected.pop("cfg", SOURCE_CFG), **injected)
    src.on_message("catalogue", catalogue(*(names or ("navigate", "pick_place"))))
    return src


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


# -- discovery --------------------------------------------------------------------------------

def test_the_catalogue_is_the_only_list_of_skills():
    src = a_source("navigate")
    assert set(src.skills()) == {"navigate"}
    src.on_message("catalogue", catalogue("navigate", "wave"))
    assert set(src.skills()) == {"navigate", "wave"} and "do wave" in src.skills()["wave"].brief()
    src.on_message("catalogue", catalogue("wave"))
    assert set(src.skills()) == {"wave"}


@pytest.mark.parametrize("doc", [None, [], "x", {}, {"skills": 3}, {"steps": [1], "running": True, "step_index": 0},
                                 {"running": True, "steps": [], "step_index": 7}])
def test_a_malformed_message_changes_nothing(doc):
    src = a_source()
    for slot in src.topics():
        src.on_message(slot, doc)
    assert set(src.skills()) == {"navigate", "pick_place"} and src.run is None


def test_a_run_is_followed_through_a_recipe_a_pause_and_its_end():
    src = a_source()
    src.on_message("state", state("navigate", 1.0, steps=["navigate", "pick_place"]))
    first = src.run
    src.on_message("state", state("navigate", 2.0, steps=["navigate", "pick_place"], paused=True))
    assert src.run.seq == first.seq and src.run.paused
    src.on_message("state", state("pick_place", 0.1, steps=["navigate", "pick_place"], index=1))
    assert (src.run.skill, src.run.seq) == ("pick_place", first.seq + 1)
    src.on_message("state", state(outcome={"success": True, "cause": "held"}))
    assert src.run.ended and src.run.success and src.run.cause == "held"


def test_a_finished_recipe_step_is_seen_to_end_before_the_next_begins():
    clock = Clock()
    src = a_source(cfg={**SOURCE_CFG, "handover_s": 2.0}, clock=clock)
    steps = ["navigate", "pick_place"]
    src.on_message("state", state("navigate", 5.0, steps=steps))
    src.on_message("state", state("pick_place", 0.0, steps=steps, index=1))
    assert (src.run.skill, src.run.ended, src.run.success, src.run.cause) == ("navigate", True, True, "arrived")
    clock.t += 1
    src.on_message("state", state("pick_place", 1.0, steps=steps, index=1))
    assert src.run.skill == "navigate"
    clock.t += 1
    src.on_message("state", state("pick_place", 2.0, steps=steps, index=1))
    assert (src.run.skill, src.run.running, src.run.seq) == ("pick_place", True, 2)


def test_a_step_waiting_for_its_inputs_is_not_running_and_a_replaced_task_did_not_succeed():
    src = a_source()
    waiting = state("navigate", 0.0, paused=True)
    waiting["steps"][0]["state"] = "pending"
    src.on_message("state", waiting)
    assert src.run is None
    src.on_message("state", state("navigate", 3.0, recipe="a"))
    src.on_message("state", {**state("pick_place", 0.0, recipe="b"), "running": False, "steps": []})
    assert src.run.ended and not src.run.success and src.run.cause == "replaced or aborted"


def test_the_same_goal_again_is_a_new_run():
    src = a_source()
    src.on_message("state", state("navigate", 9.0))
    src.on_message("state", state("navigate", 0.2))
    assert src.run.seq == 2


# -- evidence ---------------------------------------------------------------------------------

def test_a_skills_status_fields_become_keys_before_it_runs():
    src, clock = a_source(), Clock()
    sig = SkillSignals(src, clock)
    src.on_message("state", state(views={"pick_place": {"phase": "idle", "box": {"width_m": 0.3}, "cells": [1]},
                                         "navigate": {"distance_m": None}}))
    assert sig.update() is True
    assert sig.update() is False
    schema = sig.schema()
    assert {"pick_place__phase", "pick_place__box_width_m", "navigate__distance_m"} <= set(schema)
    assert schema["pick_place__phase"]["seen"] == ["idle"]
    assert set(sig.values()) == set(schema)
    mine = visible(schema, "navigate")
    assert "navigate__distance_m" in mine and "skill_running" in mine and "pick_place__phase" not in mine


def test_a_field_that_disappears_reads_null_and_a_hang_is_visible():
    src, clock = a_source(), Clock()
    sig = SkillSignals(src, clock, hung_after_s=5.0)
    src.on_message("state", state("navigate", 1.0, views={"navigate": {"distance_m": 4.0}}))
    sig.update()
    clock.t += 5
    assert sig.values()["skill_hung"] is False
    clock.t += 1
    assert sig.values()["skill_hung"] is True
    src.on_message("state", state("navigate", 8.0, views={"navigate": {}}))
    sig.update()
    assert sig.values()["navigate__distance_m"] is None and sig.values()["skill_hung"] is False


# -- the gate ---------------------------------------------------------------------------------

def a_schema(skill="navigate"):
    src = a_source()
    sig = SkillSignals(src, Clock())
    src.on_message("state", state(views={"navigate": {"phase": "idle", "distance_m": None}, "pick_place": {"phase": "idle"}}))
    sig.update()
    robot = adapter_spec.load("real_g1").manifest()["schema"]
    return visible({**robot, **sig.schema()}, skill)


def a_spec(**changes):
    spec = {
        "skill_name": "x", "description": "d",
        "atomic_propositions": {
            "upright": "True when upright_flag > 0.5. The robot stands.",
            "active": "True when skill_running. It runs.",
            "done": "True when skill_ended and skill_success. It succeeded.",
            "gave_up": "True when skill_ended and not skill_success. It failed."},
        "ltl_formulas": [{"name": "finishes", "formula": "F(active && F(done))"}],
        "named_failure_modes": [{"name": "fell", "formula": "G(upright)", "fault_category": "SAFETY", "description": ""}],
        "execution_phases": [{"phase": "Run", "enter_condition": "active", "invariant": "upright",
                              "progress_condition": "True", "exit_condition": "done"}],
        "terminal_success": {"condition": "done"}, "terminal_failure": {"condition": "gave_up"}}
    spec.update(changes)
    return copy.deepcopy(spec)


def with_ap(name, rule, **changes):
    spec = a_spec(**changes)
    spec["atomic_propositions"][name] = rule
    return spec


def mode(formula):
    return [{"name": "m", "formula": formula, "fault_category": "SAFETY"}]


def test_a_sound_spec_passes_the_gate():
    assert spec_gate.problems(a_spec(), a_schema(), compile_formula=lambda f: None) == []


@pytest.mark.parametrize("spec, needle", [
    # what a real model wrote on 2026-12-29: a fault whenever the robot is safe
    (a_spec(named_failure_modes=mode("G(!upright)")), "write G(upright)"),
    (a_spec(execution_phases=[{"phase": "Run", "invariant": "not upright"}]), "invariant of phase 'Run'"),
    # true at the start, broken by a normal end
    (a_spec(named_failure_modes=mode("G(active)")), "has just succeeded"),
    (a_spec(terminal_success={"condition": "upright"}), "terminal_success already holds"),
    (a_spec(terminal_success={"condition": "done or gave_up"}), "although the skill failed"),
    (a_spec(terminal_failure={"condition": "done or gave_up"}), "although the skill succeeded"),
    (with_ap("near", "True when navigate__distance_m < 5. Near.", named_failure_modes=mode("G(near)")), "null"),
    (with_ap("p", "True when navigate__phase == 'driving'. Drives."), "never reported"),
    # a default is not the only normal value: neither rule may pass, nor be "repaired" into the other
    (with_ap("auto", "True when nav_mode == 'AUTOMATIC'. x", named_failure_modes=mode("G(auto)")), "remove it"),
    (with_ap("auto", "True when nav_mode == 'AUTOMATIC'. x", named_failure_modes=mode("G(!auto)")), "remove it"),
    (with_ap("p", "The robot looks calm."), "has no rule"),
    (with_ap("p", "True when ().__class__.__bases__. x"), "uses Attribute"),
    (with_ap("p", "True when navigate__phase is 'idle'. x"), "use =="),
    (with_ap("p", "True when open('/etc/passwd'). x"), "uses Call"),
    (a_spec(terminal_failure={"condition": "gave_up.__class__"}), "uses Attribute"),
    (with_ap("p", "True when pick_place__phase == 'idle'. x"), "does not provide"),
    (a_spec(ltl_formulas=[]), "at least one formula"),
    (a_spec(terminal_success={}), "terminal_success.condition is empty"),
    (a_spec(named_failure_modes=[{"name": "m", "formula": "G(upright)", "fault_category": "BAD"}]), "BAD"),
    (a_spec(atomic_propositions=["upright"]), "shape"),
    ([], "shape"),
])
def test_the_gate_refuses_with_a_reason_the_model_can_act_on(spec, needle):
    found = spec_gate.problems(spec, a_schema())
    assert any(needle in p for p in found), found


def test_an_implication_is_judged_and_a_null_safe_rule_passes():
    ok = with_ap("near", "True when navigate__distance_m is None or navigate__distance_m < 5. Near.",
                 named_failure_modes=mode("G(near)"))
    assert spec_gate.problems(ok, a_schema()) == []
    bad = a_spec(named_failure_modes=mode("G(active -> !upright)"))
    assert any("violated" in p for p in spec_gate.problems(bad, a_schema()))


def test_a_formula_the_engine_cannot_build_is_a_problem():
    def compile_formula(_):
        raise SyntaxError("unexpected <")
    assert any("does not compile" in p for p in spec_gate.problems(a_spec(), a_schema(), compile_formula))


# -- the director -----------------------------------------------------------------------------

class Rig:
    def __init__(self, *names):
        self.source, self.clock = a_source(*names), Clock()
        self.asked, self.loaded, self.reports, self.pauses = [], [], [], 0
        self.d = SkillDirector(self.source, self.asked.append, lambda s, o: self.loaded.append(s["skill_name"]),
                               self._pause, self.reports.append, settle_s=3.0, retry_s=60.0, clock=self.clock)

    def _pause(self):
        self.pauses += 1

    def answer(self, name, **kw):
        req = [r for r in self.asked if r.skill.name == name][-1]
        self.d.on_spec(name, req.key, SpecResult(**(kw or {"spec": a_spec(), "origin": "t"})))

    def host(self, doc):
        self.source.on_message("state", doc)
        self.d.refresh()

    def state_of(self, name):
        return {s["name"]: s["state"] for s in self.reports[-1]["skills"]}[name]


def test_every_skill_gets_a_spec_before_it_runs_and_a_new_one_is_picked_up_live():
    r = Rig("navigate")
    assert r.asked == []                                   # the sensors are not known yet
    r.d.on_adapter(a_schema(), 1.0)
    assert [q.skill.name for q in r.asked] == ["navigate"] and r.state_of("navigate") == GENERATING
    r.answer("navigate")
    r.source.on_message("catalogue", catalogue("navigate", "wave"))
    r.d.refresh()
    assert [q.skill.name for q in r.asked] == ["navigate", "wave"]
    r.source.on_message("catalogue", catalogue("wave"))
    r.d.refresh()
    assert [s["name"] for s in r.reports[-1]["skills"]] == ["wave"]


def test_each_run_is_judged_by_its_own_spec_and_the_monitor_rests_after():
    r = Rig()
    r.d.on_adapter(a_schema(), 1.0)
    r.answer("navigate"), r.answer("pick_place")
    paused = r.pauses
    steps = ["navigate", "pick_place"]
    r.host(state("navigate", 1.0, steps=steps))
    r.host(state("navigate", 2.0, steps=steps))
    r.host(state("pick_place", 0.0, steps=steps, index=1))
    assert r.loaded == ["navigate", "pick_place"] and r.reports[-1]["run"]["monitored"]
    r.host(state(outcome={"success": True, "cause": "held"}))
    assert r.pauses == paused                              # the end is still to be observed
    r.clock.t += 3
    r.host(state(outcome={"success": True, "cause": "held"}))
    r.host(state(outcome={"success": True, "cause": "held"}))
    assert r.pauses == paused + 1


def test_a_skill_without_a_spec_is_never_judged_by_another_ones():
    r = Rig()
    r.d.on_adapter(a_schema(), 1.0)
    r.answer("navigate")
    r.host(state("navigate"))
    paused = r.pauses
    r.answer("pick_place", problems=("no",))
    r.host(state("pick_place", recipe="other"))
    assert r.loaded == ["navigate"] and r.pauses == paused + 1
    assert r.reports[-1]["run"]["monitored"] is False and r.state_of("pick_place") == FAILED


def test_a_spec_that_arrives_during_the_run_is_loaded():
    r = Rig()
    r.d.on_adapter(a_schema(), 1.0)
    r.host(state("navigate"))
    r.answer("navigate")
    assert r.loaded == ["navigate"] and r.state_of("navigate") == READY


def test_a_refused_push_stops_the_previous_spec():
    r = Rig()
    r.d.on_adapter(a_schema(), 1.0)
    r.answer("navigate")
    r.host(state("navigate"))
    paused = r.pauses
    r.d.on_spec_status(False, "navigate", ["bad"])
    assert r.pauses == paused + 1 and r.reports[-1]["run"]["monitored"] is False
    r.host(state("navigate", 2.0))
    assert r.loaded == ["navigate"]                        # not pushed again and again


def test_a_new_status_field_asks_again_only_after_the_run():
    r = Rig("navigate")
    r.d.on_adapter(a_schema(), 1.0)
    r.answer("navigate")
    r.host(state("navigate"))
    grown = {**a_schema(), "navigate__eta_s": {"doc": "number", "default": None}}
    r.d.on_adapter(grown, 1.0)
    assert len(r.asked) == 1
    r.host(state(outcome={"success": True}))
    assert len(r.asked) == 2


def test_what_the_monitor_did_not_answer_is_sent_again():
    r = Rig()
    r.d.on_adapter(a_schema(), 1.0)
    assert r.pauses == 1                                   # nothing runs
    r.clock.t += 6
    r.d.refresh()
    assert r.pauses == 2
    r.d.on_monitor_status("paused", started=False)
    r.answer("navigate")
    r.host(state("navigate"))
    r.clock.t += 6
    r.d.refresh()
    assert r.pauses == 2 and r.loaded == ["navigate", "navigate"]
    r.d.on_spec_status(True, "navigate", [])
    r.clock.t += 6
    r.d.refresh()
    assert len(r.loaded) == 2
    r.d.on_monitor_status("running", started=True)         # it restarted, with its startup spec
    assert len(r.loaded) == 3


def test_an_overtaken_request_is_not_worked_on():
    r = Rig("navigate")
    r.d.on_adapter(a_schema(), 1.0)
    first = r.asked[0].key
    r.d.on_adapter({**a_schema(), "navigate__eta_s": {"doc": "number", "default": None}}, 1.0)
    assert not r.d.wants("navigate", first) and r.d.wants("navigate", r.asked[1].key)


def test_only_an_unavailable_model_is_asked_again():
    r = Rig()
    r.d.on_adapter(a_schema(), 1.0)
    r.answer("navigate", problems=("offline",), retry=True)
    r.answer("pick_place", problems=("bad spec",))
    r.clock.t += 61
    r.d.refresh()
    assert [q.skill.name for q in r.asked] == ["navigate", "pick_place", "navigate"]


# -- where specs come from ---------------------------------------------------------------------

class FakeModel:
    model = "fake-1"

    def __init__(self, *replies):
        self.replies, self.prompts, self.schemas = list(replies), [], []

    def complete_json(self, prompt, schema=None):
        self.prompts.append(prompt)
        self.schemas.append(schema)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return copy.deepcopy(reply)


def a_request(name="navigate"):
    r = Rig()
    r.d.on_adapter(a_schema(name), 1.0)
    return next(q for q in r.asked if q.skill.name == name)


def generated(tmp_path, model):
    return GeneratedSpecs(cache_dir=str(tmp_path / "specs"), llm=LLM_CFG, client=model)


def test_a_wrong_spec_is_repaired_kept_and_not_asked_for_again(tmp_path):
    inverted = a_spec(named_failure_modes=mode("G(!upright)"))
    timed = a_spec()
    timed["execution_phases"][0].update(timing_bounds={"max_steps": 60}, progress_condition="true")
    model = FakeModel(inverted, timed)
    result = generated(tmp_path, model).find(a_request())
    assert result.problems == () and result.origin == "generated:fake-1"
    assert "walk to a place" in model.prompts[0] and "G(!upright) is violated" in model.prompts[1]
    phase = result.spec["execution_phases"][0]
    assert "timing_bounds" not in phase and phase["progress_condition"] == "True"
    assert generated(tmp_path, FakeModel()).find(a_request()).spec == result.spec


def test_a_kept_spec_that_no_longer_passes_is_not_used(tmp_path):
    source = generated(tmp_path, FakeModel(a_spec(), a_spec()))
    source.find(a_request())
    path = next((tmp_path / "specs").glob("*.json"))
    path.write_text(json.dumps(with_ap("p", "True when open('x'). x")), encoding="utf-8")
    assert source.find(a_request()).spec == a_spec()


def test_no_network_is_retried_and_a_bad_answer_is_not(tmp_path):
    offline = SpecChain([generated(tmp_path, FakeModel(LlmUnavailable("no route")))]).find(a_request())
    assert offline.retry and "no route" in offline.problems[0]
    bad = SpecChain([generated(tmp_path, FakeModel({}, {}, {}))]).find(a_request())
    assert not bad.retry and bad.problems


def test_a_hand_written_spec_comes_first(tmp_path, monkeypatch):
    import skill_monitor
    (tmp_path / "specs").mkdir()
    (tmp_path / "specs" / "formulas_navigate.json").write_text(json.dumps(a_spec()), encoding="utf-8")
    monkeypatch.setattr(skill_monitor, "_cli_config_dir", tmp_path)
    model = FakeModel()
    chain = SpecChain([SPEC_SOURCES.create({"kind": "files"}), generated(tmp_path, model)])
    assert chain.find(a_request()).origin == "file:formulas_navigate.json" and model.prompts == []


def test_a_refused_hand_written_spec_is_reported_and_not_replaced(tmp_path, monkeypatch):
    import skill_monitor
    (tmp_path / "specs").mkdir()
    path = tmp_path / "specs" / "formulas_navigate.json"
    monkeypatch.setattr(skill_monitor, "_cli_config_dir", tmp_path)
    chain = SpecChain([SPEC_SOURCES.create({"kind": "files"}), generated(tmp_path, FakeModel(a_spec()))])
    path.write_text(json.dumps(with_ap("p", "True when no_such_field > 1. x")), encoding="utf-8")
    refused = chain.find(a_request())
    assert "no_such_field" in refused.problems[0] and refused.origin.startswith("file:")
    # the author knows of a phase this robot has not shown yet
    path.write_text(json.dumps(with_ap("p", "True when navigate__phase == 'docking'. x")), encoding="utf-8")
    assert chain.find(a_request()).problems == ()


# -- the guided source: the model picks faults, code writes the spec ---------------------------

def fault(field, op, value, name="it's bad!", category="SAFETY"):
    return {"name": name, "field": field, "op": op, "value": value, "meaning": "Trouble.",
            "fault_category": category}


def picks(*faults):
    return {"description": "d", "faults": list(faults)}


def guided(tmp_path, *replies):
    model = FakeModel(*replies)
    return model, GuidedSpecs(cache_dir=str(tmp_path / "specs"), llm=LLM_CFG, client=model)


def test_a_guided_spec_keeps_the_sound_faults_and_leaves_out_the_rest(tmp_path, capsys):
    model, source = guided(tmp_path, picks(fault("upright_flag", "<", 0.5), fault("upright_flag", ">", 0.5),
                                           fault("base_pitch", ">", 0.5, "F"), fault("nav_state", "==", "no_path_found", "and")))
    result = source.find(a_request())
    assert result.problems == () and len(model.prompts) == 1
    aps = result.spec["atomic_propositions"]
    assert {"running", "done", "gave_up", "hung", "fault_it_s_bad", "fault_f", "fault_and"} == set(aps)
    assert "upright_flag < 0.5" in aps["fault_it_s_bad"]
    assert "base_pitch > 0.5 or base_pitch < -0.5" in aps["fault_f"]        # one side named, both watched
    assert "left out" in capsys.readouterr().out
    assert guided(tmp_path)[1].find(a_request()).spec == result.spec         # kept, no model asked


def test_a_guided_spec_with_nothing_sound_is_asked_for_again_then_refused(tmp_path):
    bad, good = picks(fault("upright_flag", ">", 0.5)), picks(fault("upright_flag", "<", 0.5))
    model, source = guided(tmp_path, bad, good)
    assert source.find(a_request()).problems == () and "upright_flag > 0.5" in model.prompts[1]
    assert "no usable fault" in guided(tmp_path / "b", bad, bad, bad)[1].find(a_request()).problems[0]
    empty = guided(tmp_path / "c", picks(), picks(), picks())[1].find(a_request())
    assert empty.problems == ("the model named no fault",) and not empty.retry


def test_a_guided_source_survives_a_server_that_ignores_the_schema_or_is_down(tmp_path):
    for odd in ({}, {"description": "d", "faults": [{"field": "upright_flag"}]},
                picks(*[fault("upright_flag", "< 1 or open('x') ==", 1)]), picks(fault("nope", "<", 1))):
        result = guided(tmp_path, odd, odd, odd)[1].find(a_request())
        assert result.problems and not result.spec and not result.retry
    assert guided(tmp_path, LlmUnavailable("no route"))[1].find(a_request()).retry


def test_the_answer_schema_offers_only_measured_fields_and_their_real_values(tmp_path):
    model, source = guided(tmp_path, picks(fault("upright_flag", "<", 0.5)))
    source.find(a_request())
    offered = {c["properties"]["field"]["const"]: c["properties"]
               for c in model.schemas[0]["properties"]["faults"]["items"]["anyOf"]}
    assert "upright_flag" in offered and not [f for f in offered if f.startswith(("skill_", "navigate__"))]
    # the doc says "the planner's current state: 'manual', ...": the apostrophe opens no value
    assert "no_path_found" in offered["nav_state"]["value"]["enum"]
    assert all(v.isidentifier() for v in offered["nav_state"]["value"]["enum"])
    assert offered["nav_stuck"]["value"] == {"type": "boolean"}


class Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def test_the_key_goes_in_the_header_and_the_options_in_the_body(tmp_path):
    sent = []

    def opener(request, timeout):
        sent.append((request, timeout))
        return Reply(json.dumps({"choices": [{"message": {"content": "```json\n{\"a\": 1}\n```"}}]}).encode())
    key = tmp_path / "key"
    client = OpenAiChatClient("https://llm.test/v1/", "m", api_key_file=str(key), timeout_s=5,
                              options={"temperature": 0}, opener=opener)
    with pytest.raises(LlmUnavailable, match="no API key"):
        client.complete_json("p")
    key.write_text("k1\n", encoding="utf-8")
    assert client.complete_json("p") == {"a": 1}
    request, timeout = sent[0]
    assert request.full_url == "https://llm.test/v1/chat/completions" and timeout == 5
    assert request.get_header("Authorization") == "Bearer k1"
    body = json.loads(request.data)
    assert body["temperature"] == 0 and body["response_format"] == {"type": "json_object"}
    client.complete_json("p", {"type": "object"})
    shape = json.loads(sent[1][0].data)["response_format"]
    assert shape["type"] == "json_schema" and shape["json_schema"]["schema"] == {"type": "object"}


def test_a_refused_request_is_unavailable_and_never_shows_the_key(monkeypatch):
    def opener(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 401, "no", {}, io.BytesIO(b"bad key"))
    monkeypatch.setenv("SOME_KEY", "secret-1")
    client = OpenAiChatClient("https://llm.test/v1", "m", api_key_env="SOME_KEY", opener=opener)
    with pytest.raises(LlmUnavailable, match="401") as exc:
        client.complete_json("p")
    assert "secret-1" not in str(exc.value)


# -- the host config ---------------------------------------------------------------------------

SKILLS_CFG = {"source": SOURCE_CFG,
              "specs": [{"kind": "files"}, {"kind": "generated", "cache_dir": "/x", "llm": LLM_CFG}]}


def test_the_skills_section_is_valid_and_gets_its_defaults():
    assert host_config.skills_problems(SKILLS_CFG) == []
    assert LLM_CLIENTS.kinds() == ["openai_chat"]


@pytest.mark.parametrize("change, needle", [
    ({"source": None}, "skills.source"),
    ({"source": {**SOURCE_CFG, "kind": "nope"}}, "'nope' is not one of"),
    ({"source": {**SOURCE_CFG, "state": "relative"}}, "absolute topic"),
    ({"source": {**SOURCE_CFG, "handover_s": "2"}}, "handover_s"),
    ({"hung_after_s": -1}, "hung_after_s"),
    ({"specs": []}, "at least one"),
    ({"specs": [{"kind": "generated", "cache_dir": "/x"}]}, "missing 'llm'"),
    ({"specs": [{"kind": "generated", "cache_dir": "/x", "llm": LLM_CFG, "client": 1}]}, "unknown key 'client'"),
    ({"specs": [{"kind": "generated", "cache_dir": "/x",
                 "llm": {**LLM_CFG, "url": "http://h/v1", "api_key_env": "K"}}]}, "plain http"),
    ({"settle_s": "3"}, "settle_s"),
    ({"poll": 1}, "unknown key 'poll'"),
])
def test_a_wrong_skills_section_is_refused(change, needle):
    found = host_config.skills_problems({**SKILLS_CFG, **change})
    assert any(needle in p for p in found), found


# -- the ROS wiring ----------------------------------------------------------------------------

needs_stub = pytest.mark.skipif(ros_stub.real_ros_present(), reason="these tests drive a stub")


def msg(doc):
    return ros_stub.Message(doc if isinstance(doc, str) else json.dumps(doc))


def robot_adapter():
    from skill_monitor.backend.adapters.declarative import DeclarativeAdapter
    slots = [s.id for s in adapter_spec.load("real_g1").sources if s.topic is None]
    return DeclarativeAdapter("real_g1", bindings={s: {"topic": f"/test/{s}"} for s in slots})


@needs_stub
def test_the_evaluator_announces_a_grown_schema_and_the_node_loads_the_running_skill():
    ros_stub.install()
    from skill_monitor.backend.adapters.skill_aware import SkillAwareAdapter
    from skill_monitor.backend.evaluator_node import GenericClientNode
    from skill_monitor.backend.skills_node import SkillsNode

    adapter = SkillAwareAdapter(robot_adapter(), SKILL_SOURCES.create(SOURCE_CFG))
    evaluator = GenericClientNode(adapter, api_url="http://127.0.0.1:0/unused", model="none")
    adapter._on_message("catalogue", catalogue("navigate"))
    adapter._on_message("state", state(views={"navigate": {"phase": "idle"}}))
    sent = [json.loads(m) for m in evaluator.publishers[api.ADAPTER].sent]
    assert len(sent) == 2 and "navigate__phase" in sent[-1]["schema"]
    assert all(api.validate_adapter(m) == [] for m in sent)
    adapter.tick()
    assert adapter.get_sensor_eval()["navigate__phase"] == "idle"
    assert adapter.data_health()["skills"]["refreshed"] is True

    chain = SpecChain([type("Fixed", (), {"find": lambda self, req: SpecResult(a_spec(), origin="t")})()])
    node = SkillsNode(SKILL_SOURCES.create(SOURCE_CFG), chain, 3.0, 60.0, submit=lambda work: work())
    node._on_skills("catalogue", catalogue("navigate"))
    node._on_adapter(msg(sent[-1]))
    node._on_adapter(msg("not json"))
    node._on_skills("state", state("navigate"))
    load = json.loads(node.publishers[api.LOAD_SPEC].sent[-1])
    assert api.validate_load_spec(load) == [] and load["spec"]["skill_name"] == "navigate"
    report = json.loads(node.publishers[api.SKILLS].sent[-1])
    assert api.validate_skills(report) == [] and report["run"]["monitored"]


@needs_stub
def test_a_rule_over_a_null_field_is_unknown_and_never_sent_to_a_model():
    ros_stub.install()
    from skill_monitor.backend.evaluator_node import GenericClientNode
    node = GenericClientNode(robot_adapter(), api_url="http://127.0.0.1:0/unused", model="none")
    node._query_llm = lambda prompt: pytest.fail("a model was asked")
    node._process_evaluation({
        "required_aps": ["near"], "sensor_eval": {"d": None}, "debug": {}, "seq": 1, "t": 1.0,
        "state_desc": {"ap_descriptions": {"near": "True when d < 5. Near."}}})
    sent = json.loads(node.publishers[api.OBSERVATION].sent[-1])
    assert sent["unknown_aps"] == ["near"] and sent["ap_values"] == {}

"""The evaluator's envelopes fed into a real monitor node, in one process.

`test_evaluator_node.py` pins what the evaluator publishes and `test_monitor_node.py`
what the monitor does with a hand-built envelope. Neither shows what happens when the
two meet, which is where api.OBSERVATION changes behaviour: the monitor steps on it
instead of the legacy dict, admits it by the clock's seq, and grades failure modes over
the sources `data_health` calls stale. Three cases, the ones that could go wrong:

  1. the evaluator's timer runs faster than the clock -> one step per clock tick;
  2. sources that publish rarely or never do not de-escalate a fault whose own
     evidence is fresh;
  3. the clock dies after being heard -> the monitor goes back to the legacy wire.

Both nodes run on `tests/ros_stub.py`; the automaton is `test_monitor_node`'s fake.
Messages are carried from one node's publishers to the other's callbacks by hand.
"""

from __future__ import annotations

import json

import pytest

import ros_stub

pytestmark = pytest.mark.skipif(
    ros_stub.real_ros_present(),
    reason="a real rclpy is installed; these tests drive a stub and must not shadow it",
)

ros_stub.install()

import test_evaluator_node as ev_t                              # noqa: E402
import test_monitor_node as mon_t                               # noqa: E402
from skill_monitor.backend.adapters.declarative import DeclarativeAdapter  # noqa: E402
from skill_monitor.backend.evaluator_node import GenericClientNode         # noqa: E402
from skill_monitor.core import api                              # noqa: E402
from skill_monitor.core.automata import FailureModeInfo, MonitorStatus  # noqa: E402
from skill_monitor.core.monitor_action import Action            # noqa: E402

UPRIGHT = "True when upright_flag > 0.5."


class Rig:
    """An evaluator over real_g1 and a monitor watching `G(upright)` as a SAFETY mode."""

    def __init__(self):
        self.t = [100.0]
        adapter = DeclarativeAdapter(descriptor="real_g1", clock=lambda: self.t[0],
                                     bindings=ev_t.host_bindings())
        self.ev = GenericClientNode(adapter, api_url="http://127.0.0.1:0/unused",
                                    model="none")
        self.ev.query_queue = ev_t._Capture()
        self.ev.idle = False
        self.ev.required_aps = ["upright"]
        self.ev.state_desc = {"skill_name": "walk",
                              "ap_descriptions": {"upright": UPRIGHT}}

        spec = mon_t.a_spec(
            atomic_propositions={"upright": UPRIGHT},
            ltl_formulas=[],
            named_failure_modes=[{"name": "fell_over", "formula": "G(upright)",
                                  "fault_category": "SAFETY",
                                  "description": "The base must stay up."}],
        )
        self.fell = mon_t.FakeMonitor(
            "fell_over", "G(upright)",
            failure_mode=FailureModeInfo(name="fell_over", fault_category="SAFETY",
                                         description="down"),
            violated_when=lambda obs: obs.get("upright") is False)
        self.mon = mon_t.a_node(spec, monitors=[self.fell])
        self.mon._now = lambda: self.t[0]
        self.mon.adapter_callback(ros_stub.Message(
            ev_t.published(self.ev, api.ADAPTER)[0]))
        self._sent = {api.OBSERVATION: 0, ev_t.LEGACY_EVALUATIONS: 0}
        self.odom = next(s for s in adapter.spec.sources if s.id == "odom")

    @property
    def steps(self):
        return len(self.mon.multi.steps)

    def pulse(self, seq):
        msg = ev_t.a_pulse(seq, t=self.t[0])
        self.ev.tick_callback(msg)
        self.mon.tick_callback(ros_stub.Message(msg.data))

    def odom_msg(self, z):
        self.ev.adapter._on_message(self.odom, _odom(z))

    def timer(self, dt=0.1):
        """One evaluator timer tick; carry what it published to the monitor."""
        self.t[0] += dt
        ev_t.one_tick(self.ev)
        for topic, deliver in ((api.OBSERVATION, self.mon.observation_callback),
                               (ev_t.LEGACY_EVALUATIONS, self.mon.legacy_eval_callback)):
            sent = ev_t.published(self.ev, topic)
            for data in sent[self._sent[topic]:]:
                deliver(ros_stub.Message(data))
            self._sent[topic] = len(sent)


def _odom(z):
    return {"pose": {"pose": {"position": {"x": 0.0, "y": 0.0, "z": z},
                              "orientation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0}}},
            "twist": {"twist": {"linear": {"x": 0.0, "y": 0.0, "z": 0.0},
                                "angular": {"x": 0.0, "y": 0.0, "z": 0.0}}}}


def test_a_timer_faster_than_the_clock_steps_the_monitor_once_per_tick():
    rig = Rig()
    for seq in (1, 2, 3):
        rig.pulse(seq)
        for _ in range(10):
            rig.odom_msg(0.75)
            rig.timer(0.1)
    assert rig.steps == 3, "the automaton must step once per clock tick, not per timer tick"
    assert rig.mon._envelope_seen and not rig.mon._legacy_readmitted


def test_silent_untracked_sources_do_not_de_escalate_a_fall_the_odometry_proves():
    """goal, vision and camera never publish here, and status is silent too. The fall is
    proved by fresh odometry, so the verdict must still stop the robot."""
    rig = Rig()
    rig.pulse(1)
    rig.odom_msg(0.75)
    rig.timer()
    rig.pulse(2)
    rig.odom_msg(0.2)
    rig.timer()

    sent = [json.loads(m) for m in ev_t.published(rig.ev, api.OBSERVATION)]
    assert sent[-1]["ap_values"] == {"upright": False}, "sanity: the fall was evaluated"
    health = sent[-1]["data_health"]
    assert health["odom"]["refreshed"] is True
    assert health["goal"]["refreshed"] is False     # never heard: says so, but untracked

    v = mon_t.verdicts(rig.mon)[-1]
    fell = next(fm for fm in v["failure_modes"] if fm["name"] == "fell_over")
    assert rig.fell.status is MonitorStatus.VIOLATED
    assert fell["confidence"] == 1.0, "a silent source unrelated to the fall graded it"
    assert Action[v["intervention"]["action"]] >= Action.HALT


def test_a_tick_without_a_sample_does_not_make_a_fresh_source_stale():
    """odom delivered 0.3 s ago and not since: one empty tick window is not staleness."""
    rig = Rig()
    rig.pulse(1)
    rig.odom_msg(0.2)
    rig.timer(0.1)
    rig.pulse(2)
    rig.timer(0.2)                                  # no odom in this window
    last = json.loads(ev_t.published(rig.ev, api.OBSERVATION)[-1])
    assert last["data_health"]["odom"]["samples_this_tick"] == 0
    assert last["data_health"]["odom"]["refreshed"] is True
    v = mon_t.verdicts(rig.mon)[-1]
    assert Action[v["intervention"]["action"]] >= Action.HALT


def _clock_dies(rig):
    """One stepped tick, then the clock goes quiet while the evaluator keeps running."""
    rig.pulse(1)
    rig.odom_msg(0.75)
    rig.timer()
    assert rig.steps == 1
    # The evaluator keeps evaluating; its envelope repeats seq 1 and is not sent, and
    # the legacy copy is demoted -- so nothing steps...
    for _ in range(5):
        rig.odom_msg(0.75)
        rig.timer(1.0)
    assert rig.steps == 1 and not rig.mon._legacy_readmitted
    # ...until ten of the clock's periods have passed, when the heartbeat re-admits it.
    rig.t[0] += 10.0
    rig.mon.heartbeat()
    assert rig.mon._legacy_readmitted


def test_when_the_clock_dies_a_fall_is_still_seen_on_the_legacy_wire():
    rig = Rig()
    _clock_dies(rig)
    rig.odom_msg(0.2)
    rig.timer(1.0)
    assert rig.steps == 2
    assert rig.fell.status is MonitorStatus.VIOLATED, "a fall with no clock went unseen"


def test_when_the_clock_returns_the_envelope_takes_over_again():
    rig = Rig()
    _clock_dies(rig)
    rig.odom_msg(0.75)
    rig.timer(1.0)
    assert rig.steps == 2
    rig.pulse(30)
    rig.odom_msg(0.75)
    rig.timer(0.1)
    assert not rig.mon._legacy_readmitted
    assert rig.steps == 3, "the returning envelope and the legacy copy both stepped"

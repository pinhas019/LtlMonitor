"""What the evaluator announces about the robot, driven without a ROS graph.

Two things are pinned: **the adapter manifest goes out on both wires**, and (at the end
of the file) **api.OBSERVATION**: evaluated on this node's timer, numbered by the clock.

That payload had subscribers on the new wire and no publisher. The monitor listens on
`api.ADAPTER` and `/ltl/adapter` both, the gateway serves `api.ADAPTER` as a latched
GET, and the console's raw-echo source picker is keyed on it -- so against a real robot
the picker had nothing in it and an operator could not name a single source to echo.
`docs/api.md` names P3 the producer, and P3 published only the legacy topic. Nothing
failed loudly; the console simply said it did not know what the robot had.

`tests/ros_stub.py` supplies the graph. The LLM is never reached: a rule-based
descriptor leaves `llm_aps` empty, and nothing here arms a query.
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

from rclpy.qos import DurabilityPolicy                                     # noqa: E402
from skill_monitor.backend.adapters.declarative import DeclarativeAdapter  # noqa: E402
from skill_monitor.backend import evaluator_node                            # noqa: E402
from skill_monitor.backend.evaluator_node import GenericClientNode         # noqa: E402
from skill_monitor.core import adapter_spec, api                            # noqa: E402

LEGACY_ADAPTER = evaluator_node._LEGACY_ADAPTER


def host_bindings(descriptor="real_g1"):
    """A slot-only descriptor (real_g1) bound the way a host binds it, to test topics."""
    slots = [x.id for x in adapter_spec.load(descriptor).sources if x.topic is None]
    return {sid: {"topic": f"/test/{sid}"} for sid in slots} or None


def a_node(descriptor="real_g1"):
    """The evaluator over a shipped descriptor. `api_url` is never called: the G1 spec
    is rule-based, so no atomic proposition is ever queued for a model."""
    return GenericClientNode(
        DeclarativeAdapter(descriptor=descriptor, bindings=host_bindings(descriptor)),
        api_url="http://127.0.0.1:0/unused", model="none")


def published(node, topic):
    pub = node.publishers.get(topic)
    return list(pub.sent) if pub else []


# =============================================================================
# The adapter manifest, on both wires
# =============================================================================

def test_the_adapter_manifest_goes_out_on_the_contract_topic():
    """The regression. Without this the gateway has no adapter to serve, so the
    console's echo picker is empty and a real robot's sources cannot be named."""
    node = a_node()
    sent = published(node, api.ADAPTER)
    assert len(sent) == 1, f"{api.ADAPTER} was published {len(sent)} times, want exactly 1"
    payload = json.loads(sent[0])
    assert payload["adapter"] == "real_g1"
    assert [s["id"] for s in payload["sources"]] == \
        [s.id for s in node.adapter.spec.sources]


def test_the_legacy_wire_still_carries_it_too():
    """P5 and P7 still read `/ltl/adapter`. Both wires stay live during the migration,
    which is the same rule every other topic follows -- the stack has to run at every
    commit, not only after the last package lands."""
    node = a_node()
    assert len(published(node, LEGACY_ADAPTER)) == 1


def test_both_wires_carry_the_identical_document():
    """Byte-identical, not merely equivalent. Two consumers reading two topics must not
    be able to disagree about what this robot can observe -- and a re-serialisation is
    exactly where a key order or a float repr quietly diverges."""
    node = a_node()
    assert published(node, api.ADAPTER)[0] == published(node, LEGACY_ADAPTER)[0]


def test_the_announcement_is_latched_on_both_wires():
    """It is announced once, at startup. A console that connects a minute later has to
    still receive it, or the picker is empty for a robot that is working perfectly."""
    node = a_node()
    for topic in (api.ADAPTER, LEGACY_ADAPTER):
        qos = node.publishers[topic].qos
        assert qos is not None, f"{topic} was created with no QoS profile"
        assert getattr(qos, "durability", None) == DurabilityPolicy.TRANSIENT_LOCAL, \
            f"{topic} is not latched; a late subscriber would hear nothing"


def test_what_it_announces_is_what_the_adapter_says_it_can_observe():
    """The manifest is the adapter's own, passed through the contract's builder and not
    reassembled here. A schema this file rebuilt could drift from the one the fold
    actually uses, and the drift would be invisible: nothing validates on receipt."""
    node = a_node()
    payload = json.loads(published(node, api.ADAPTER)[0])
    for key, value in node.adapter.manifest().items():
        assert payload[key] == value, f"the wire altered {key}"


def test_the_announcement_satisfies_the_contract_it_is_published_under():
    """It did not. `AdapterSpec.manifest` returns `api.build_adapter`'s keyword
    arguments precisely so the shape cannot drift, and P3 published the bare dict --
    so what went out carried no `schema_version` and failed `api.validate_adapter`.
    Nothing complained, because no consumer validates an adapter on receipt."""
    node = a_node()
    payload = json.loads(published(node, api.ADAPTER)[0])
    assert api.validate_adapter(payload) == []
    assert payload["schema_version"] == api.SCHEMA_VERSION


@pytest.mark.parametrize("descriptor", ["real_g1", "mujoco", "isaac_lab"])
def test_every_shipped_descriptor_announces_itself(descriptor):
    node = a_node(descriptor)
    payload = json.loads(published(node, api.ADAPTER)[0])
    assert payload["adapter"] == descriptor
    assert payload["sources"], f"{descriptor} announced no sources at all"
    assert api.validate_adapter(payload) == []


# =============================================================================
# api.OBSERVATION: driven by this node's timer, numbered by the clock
# =============================================================================
#
# The worker is a live daemon thread, so a test that queued a real snapshot would race
# it for the item. `armed` swaps in a queue the worker can never drain, and the tests
# hand the captured snapshot to `_process_evaluation` themselves.

import queue as _queue  # noqa: E402
import time as _time  # noqa: E402

from std_msgs.msg import String  # noqa: E402

LEGACY_EVALUATIONS = evaluator_node._LEGACY_EVALUATIONS


class _Capture:
    """Stands in for `query_queue`: keeps what is put, hands the worker nothing."""

    def __init__(self):
        self.items = []

    def put(self, item):
        self.items.append(item)

    def qsize(self):
        return len(self.items)

    def get(self, timeout=None):
        _time.sleep(timeout or 0)
        raise _queue.Empty


def armed(aps=("upright",), descs=None):
    node = a_node()
    node.query_queue = _Capture()
    node.idle = False
    node.required_aps = list(aps)
    node.state_desc = {"skill_name": "nav", "ap_descriptions": descs or {
        "upright": "True when upright_flag > 0.5."}}
    return node


def a_pulse(seq, t=None):
    return String(data=json.dumps(api.build_tick(
        seq=seq, t=float(seq) if t is None else t, tick_hz=1.0, mode="wall", t0=100.0)))


def one_tick(node):
    """One timer tick, then the worker's half of it, synchronously."""
    node.evaluate_and_publish()
    node._process_evaluation(node.query_queue.items.pop())


def observations(node):
    return [json.loads(m) for m in published(node, api.OBSERVATION)]


def test_with_no_clock_the_observation_carries_its_own_count():
    node = armed()
    one_tick(node)
    one_tick(node)
    sent = observations(node)
    assert [o["seq"] for o in sent] == [1, 2]
    assert {o["clock"] for o in sent} == {"internal"}
    assert all(api.validate_observation(o) == [] for o in sent)


def test_once_a_clock_pulses_the_observation_carries_its_seq_and_only_once():
    """The monitor admits by seq against the clock's own; a private count would be
    refused. The timer may run faster than the clock: one observation per clock tick,
    while the legacy wire keeps one per timer tick as before."""
    node = armed()
    node.tick_callback(a_pulse(41, t=41.5))
    one_tick(node)
    one_tick(node)                        # the timer again, the clock has not moved
    node.tick_callback(a_pulse(42))
    one_tick(node)

    sent = observations(node)
    assert [(o["seq"], o["clock"]) for o in sent] == [(41, "external"), (42, "external")]
    assert sent[0]["t"] == 41.5
    assert len(published(node, LEGACY_EVALUATIONS)) == 3, "the legacy wire changed rate"


def test_the_timer_still_closes_the_window_not_the_pulse():
    node = armed()
    node.adapter.state.update("odom", {"pose": {"pose": {"position": {"x": 3.0, "y": 0, "z": 0.7},
                                       "orientation": {"x": 0, "y": 0, "z": 0, "w": 1}}},
                                       "twist": {"twist": {"linear": {"x": 0, "y": 0, "z": 0},
                                                           "angular": {"x": 0, "y": 0, "z": 0}}}})
    node.tick_callback(a_pulse(5))
    assert node.adapter.state.updates_since_tick == 1, "a pulse closed the window"
    node.evaluate_and_publish()
    assert node.adapter.state.updates_since_tick == 0


def test_a_malformed_pulse_is_refused_rather_than_adopted():
    node = armed()
    node.tick_callback(a_pulse(3))
    node.tick_callback(String(data='{"schema_version": 1, "seq": 99}'))
    node.tick_callback(String(data="not json at all"))
    one_tick(node)
    assert observations(node)[0]["seq"] == 3


def test_every_declared_source_reports_its_health_on_the_observation():
    """All six real_g1 sources, not the three `tracked` ones: `goal` is untracked and
    `dist_to_goal` comes from it."""
    node = armed()
    one_tick(node)
    health = observations(node)[0]["data_health"]
    assert set(health) == {s.id for s in node.adapter.spec.sources}
    assert "goal" in health and not next(
        s for s in node.adapter.spec.sources if s.id == "goal").tracked
    for source_id, entry in health.items():
        assert set(entry) == set(api._DATA_HEALTH_FIELDS), source_id


def test_an_unevaluable_ap_is_unknown_on_the_envelope_and_false_on_the_legacy_wire():
    """On a safety AP False is not neutral -- it reads as "the way is clear" -- so the
    envelope names it in `unknown_aps`. The legacy dict keeps its False default on
    purpose; changing that is P10's."""
    node = armed(aps=("upright", "collision_risk"), descs={
        "upright": "True when upright_flag > 0.5.",
        "collision_risk": "whatever the operator thinks looks dangerous"})
    node._query_llm = lambda prompt: {}             # no model reachable
    one_tick(node)

    envelope = observations(node)[0]
    assert envelope["unknown_aps"] == ["collision_risk"]
    assert "collision_risk" not in envelope["ap_values"]
    assert json.loads(published(node, LEGACY_EVALUATIONS)[0])["collision_risk"] is False


def test_an_idle_evaluator_publishes_no_observation():
    node = a_node()
    node.query_queue = _Capture()
    node.tick_callback(a_pulse(1))
    node.evaluate_and_publish()
    assert node.query_queue.items == [] and observations(node) == []


# =============================================================================
# data_health in the adapter
# =============================================================================

def test_samples_are_counted_per_source_and_reset_by_the_tick():
    t = [10.0]
    adapter = DeclarativeAdapter(descriptor="real_g1", clock=lambda: t[0],
                                 bindings=host_bindings())
    status = next(s for s in adapter.spec.sources if s.id == "status")
    for _ in range(3):
        adapter._on_message(status, String(data='{"x": 1}'))
    adapter.tick()
    h = adapter.data_health()
    assert (h["status"]["samples_this_tick"], h["status"]["refreshed"]) == (3, True)
    assert h["status"]["rate_hz"] == 3 * adapter.spec.tick_hz
    assert (h["odom"]["samples_this_tick"], h["odom"]["refreshed"]) == (0, False)
    adapter.tick()
    assert adapter.data_health()["status"]["samples_this_tick"] == 0


def test_refreshed_is_the_sources_freshness_not_this_ticks_arrivals():
    """The monitor grades failure modes over a `refreshed: false` source below HALT, so
    one empty tick window must not flip it: only `max_age_s` without a decoded message
    does. An untracked (event-driven) source is refreshed once it has been heard."""
    t = [10.0]
    adapter = DeclarativeAdapter(descriptor="real_g1", clock=lambda: t[0],
                                 bindings=host_bindings())
    src = {s.id: s for s in adapter.spec.sources}
    adapter._on_message(src["status"], String(data='{"x": 1}'))
    adapter._on_message(src["goal"], {"pose": {}})
    adapter.tick()
    adapter.tick()                                  # an empty window
    t[0] += src["status"].max_age_s / 2
    h = adapter.data_health()
    assert (h["status"]["samples_this_tick"], h["status"]["refreshed"]) == (0, True)
    t[0] += src["status"].max_age_s
    assert adapter.data_health()["status"]["refreshed"] is False
    assert adapter.data_health()["goal"]["refreshed"] is True, "event-driven silence is not staleness"
    adapter._on_message(src["status"], String(data="{not json"))
    assert adapter.data_health()["status"]["refreshed"] is False, "garbage refreshed it"


def test_malformed_json_counts_as_dropped_and_still_refreshes_the_age():
    """A publisher sending garbage is live-and-useless, which must not read like silent."""
    t = [10.0]
    adapter = DeclarativeAdapter(descriptor="real_g1", clock=lambda: t[0],
                                 bindings=host_bindings())
    status = next(s for s in adapter.spec.sources if s.id == "status")
    t[0] = 15.0
    assert adapter.data_health()["status"]["age_s"] == 5.0
    adapter._on_message(status, String(data="{not json"))
    t[0] = 16.0
    h = adapter.data_health()["status"]
    assert (h["dropped"], h["age_s"]) == (1, 1.0)

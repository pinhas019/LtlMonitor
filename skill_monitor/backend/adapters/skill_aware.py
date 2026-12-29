"""Any robot adapter, plus what the skills report about themselves (core/skill_signals.py).

A decorator over a `SensorAdapter`: the robot's descriptor stays as it is, and the skill
keys join its schema, its values and its health. The schema grows when a skill announces a
new field; `on_schema` is then called so the evaluator can announce it again.
"""

from __future__ import annotations

import json
import time

from skill_monitor.backend.adapters.base import Freshness, SensorAdapter
from skill_monitor.core.skill_signals import SOURCE_ID, SkillSignals
from skill_monitor.core.skill_source import SkillSource


class SkillAwareAdapter(SensorAdapter):
    def __init__(self, robot: SensorAdapter, source: SkillSource, stale_after: float = 2.0,
                 clock=time.monotonic, hung_after_s: float = 60.0):
        self.robot, self.source = robot, source
        self.signals = SkillSignals(source, clock, hung_after_s)
        self.on_schema = lambda: None
        self._clock, self._stale_after = clock, stale_after
        self._fresh = Freshness([SOURCE_ID], stale_after=stale_after, clock=clock)
        self._last, self._count, self._samples, self._dropped = clock(), 0, 0, 0

    def register_subscriptions(self, node) -> None:
        self.robot.register_subscriptions(node)
        subscribe_json(node, self.source.topics(), self._on_message)

    def _on_message(self, slot, doc) -> None:
        self._last = self._clock()
        if doc is None:
            self._dropped += 1
            return
        self.source.on_message(slot, doc)
        self._count += 1
        if slot == self.source.heartbeat:
            self._fresh.stamp(SOURCE_ID)
        if self.signals.update():
            self.on_schema()

    def tick(self) -> None:
        self.robot.tick()
        self._samples, self._count = self._count, 0

    def schema(self) -> dict:
        return {**self.robot.schema(), **{k: v["doc"] for k, v in self.signals.schema().items()}}

    def schema_keys(self) -> frozenset:
        return frozenset(self.schema())

    def get_sensor_eval(self) -> dict:
        return self.validate_sensor_eval({**self.robot.get_sensor_eval(), **self.signals.values()})

    def describe(self) -> dict:
        run = self.source.run
        return {**self.robot.describe(), "skill": run.skill if run else "—"}

    def stale_sources(self) -> tuple:
        return tuple(self.robot.stale_sources()) + self._fresh.stale_sources()

    def confidence(self) -> float:
        return min(self.robot.confidence(), self._fresh.confidence())

    def data_health(self) -> dict:
        return {**self.robot.data_health(), SOURCE_ID: {
            "rate_hz": self._samples * self._tick_hz(), "expected_hz": self._tick_hz(),
            "age_s": self._clock() - self._last, "samples_this_tick": self._samples,
            "refreshed": not self._fresh.stale_sources(), "dropped": self._dropped, "tracked": True}}

    def _tick_hz(self) -> float:
        return float(self.robot.manifest().get("tick_hz", 1.0))

    def set_raw_echo(self, source_id) -> bool:
        return self.robot.set_raw_echo(source_id)

    def take_raw_echo(self):
        return self.robot.take_raw_echo()

    def manifest(self) -> dict:
        m = self.robot.manifest()
        signals = self.signals.schema()
        return {**m, "schema": {**m["schema"], **signals}, "sources": [*m["sources"], {
            "id": SOURCE_ID, "topic": self.source.topics()[self.source.heartbeat], "type": "std_msgs/msg/String",
            "expected_hz": self._tick_hz(), "max_age_s": self._stale_after, "required": False,
            "tracked": True, "keys": sorted(signals), "steps": []}]}


def subscribe_json(node, topics: dict, callback) -> None:
    """Subscribe to latched JSON topics; `callback(slot, doc)`, doc None when it is not JSON."""
    from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
    from std_msgs.msg import String
    latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                         reliability=ReliabilityPolicy.RELIABLE, history=HistoryPolicy.KEEP_LAST)

    def receiver(slot):
        def receive(msg):
            try:
                doc = json.loads(msg.data)
            except ValueError:
                doc = None
            callback(slot, doc)
        return receive

    for slot, topic in topics.items():
        node.create_subscription(String, topic, receiver(slot), latched)

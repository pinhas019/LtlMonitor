"""Finds the robot's skills, gets each one a spec, and loads the running one's into the monitor.

    python3 -m skill_monitor.backend.skills_node --host-config host.yaml

ROS wiring only. What a skill is: core/skill_source.py; when to load, pause or ask for a
spec: core/skill_director.py; who writes it: describer/spec_source.py. All chosen by the
host config's `skills` section.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String

from skill_monitor import host_config
from skill_monitor.backend.adapters.skill_aware import subscribe_json
from skill_monitor.core import api
from skill_monitor.core.skill_director import SkillDirector
from skill_monitor.core.skill_source import SKILL_SOURCES
from skill_monitor.describer.spec_source import SPEC_SOURCES, SpecChain

_LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                      reliability=ReliabilityPolicy.RELIABLE, history=HistoryPolicy.KEEP_LAST)


class SkillsNode(Node):
    def __init__(self, source, chain, settle_s: float, retry_s: float, submit=None):
        super().__init__("skill_monitor_skills")
        self._source, self._chain = source, chain
        # One worker: a model is asked about one skill at a time.
        self._submit = submit or ThreadPoolExecutor(max_workers=1, thread_name_prefix="specs").submit
        # The worker answers from its own thread; the director is not thread safe.
        self._lock = threading.RLock()
        self._load_pub = self.create_publisher(String, api.LOAD_SPEC, 10)
        self._command_pub = self.create_publisher(String, api.COMMAND, 10)
        self._skills_pub = self.create_publisher(String, api.SKILLS, _LATCHED)
        self.director = SkillDirector(source, self._request, self._load, self._pause, self._report,
                                      settle_s=settle_s, retry_s=retry_s)
        self.create_subscription(String, api.ADAPTER, self._on_adapter, _LATCHED)
        self.create_subscription(String, api.SPEC_STATUS, self._on_spec_status, 10)
        self.create_subscription(String, api.MONITOR_STATUS, self._on_monitor_status, _LATCHED)
        subscribe_json(self, source.topics(), self._on_skills)

    # -- in -------------------------------------------------------------------

    def _on_skills(self, slot, doc) -> None:
        if doc is None:
            self.get_logger().warn(f"{slot}: not JSON, ignored")
            return
        with self._lock:
            self._source.on_message(slot, doc)
            self.director.refresh()

    def _on_adapter(self, msg) -> None:
        payload = self._valid(msg, api.validate_adapter)
        if payload is not None:
            with self._lock:
                self.director.on_adapter(payload["schema"], float(payload["tick_hz"]))

    def _on_spec_status(self, msg) -> None:
        payload = self._valid(msg, api.validate_spec_status)
        if payload is not None:
            with self._lock:
                self.director.on_spec_status(payload["ok"], payload["skill_name"], payload["problems"])

    def _on_monitor_status(self, msg) -> None:
        payload = self._valid(msg, api.validate_monitor_status)
        if payload is not None:
            with self._lock:
                self.director.on_monitor_status(payload["state"], payload.get("reason") == api.MONITOR_STARTED)

    def _valid(self, msg, validate):
        try:
            payload = json.loads(msg.data)
        except ValueError as exc:
            payload, problems = None, [str(exc)]
        else:
            problems = validate(payload)
        if problems:
            self.get_logger().warn(f"ignored: {'; '.join(problems)}")
            return None
        return payload

    # -- out ------------------------------------------------------------------

    def _request(self, request) -> None:
        name = request.skill.name
        self.get_logger().info(f"skill '{name}': asking for a spec")

        def work():
            with self._lock:
                if not self.director.wants(name, request.key):
                    return
            result = self._chain.find(request)
            self.get_logger().info(
                f"skill '{name}': " + (f"spec from {result.origin}" if result.spec and not result.problems
                                       else f"no spec: {'; '.join(result.problems)}"))
            with self._lock:
                self.director.on_spec(name, request.key, result)
        self._submit(work)

    def _load(self, spec, origin) -> None:
        self._send(self._load_pub, api.build_load_spec(spec=spec, source=origin or "pushed"))

    def _pause(self) -> None:
        self._send(self._command_pub, api.build_command(command="pause"))

    def _report(self, snapshot) -> None:
        self._send(self._skills_pub, api.build_skills(**snapshot))

    @staticmethod
    def _send(pub, payload) -> None:
        pub.publish(String(data=json.dumps(payload)))


def _compile(formula: str) -> None:
    from skill_monitor.core.automata import LTLMonitor        # needs Spot
    LTLMonitor(formula, name=formula)


def build(cfg: dict) -> SkillsNode:
    """The node a validated `skills` section describes."""
    chain = SpecChain(SPEC_SOURCES.create(s, compile_formula=_compile) for s in cfg["specs"])
    return SkillsNode(SKILL_SOURCES.create(cfg["source"]), chain, cfg["settle_s"], cfg["retry_s"])


def main() -> None:
    from rclpy.utilities import remove_ros_args
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--host-config", required=True, metavar="YAML")
    args = parser.parse_args(remove_ros_args(args=sys.argv)[1:])
    cfg = host_config.load(args.host_config)["skills"]
    if cfg is None:
        sys.exit("the host config has no `skills` section")
    rclpy.init(args=sys.argv)
    node = build(cfg)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()

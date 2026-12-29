"""Which skills the robot offers right now, and which one is running.

A `SkillSource` turns a host's own messages into two things the monitor understands: the
live catalogue (`skills()`) and the current run (`run`). It never lists a skill: whatever
the host announces is what exists. Pure: the node subscribes to `topics()` and hands every
parsed JSON message to `on_message`.
"""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field, replace

from skill_monitor.core.registry import Registry

SKILL_SOURCES = Registry("skills.source")


@dataclass(frozen=True)
class SkillDescriptor:
    """A skill as it describes itself."""

    name: str
    description: str = ""
    params: tuple = ()
    objects: tuple = ()
    raw: dict = field(default_factory=dict, compare=False)

    def brief(self) -> str:
        """The free-language text a spec is written from."""
        lines = [f"{self.name}: {self.description}"]
        for p in self.params:
            choices = f", one of {p['choices']}" if p.get("choices") else ""
            need = "required" if p.get("required") else "optional"
            lines.append(f"- parameter {p.get('key')} ({p.get('kind')}, {need}{choices}): {p.get('help', '')}")
        if self.raw.get("moves_arms"):
            lines.append("- it moves the arms and handles objects, so being close to things is normal")
        if self.objects:
            lines.append(f"- objects it handles: {', '.join(self.objects)}")
        return "\n".join(lines)


@dataclass(frozen=True)
class SkillRun:
    """One execution of one skill. `seq` grows by one per run this source has seen."""

    skill: str
    seq: int
    running: bool = True
    paused: bool = False
    success: bool = False
    cause: str = ""
    elapsed_s: float = 0.0

    @property
    def ended(self) -> bool:
        return not self.running


class SkillSource(ABC):
    #: The slot that repeats while the host is alive; its silence means stale skill data.
    heartbeat: str

    def __init__(self):
        self.run: SkillRun | None = None

    @abstractmethod
    def topics(self) -> dict:
        """slot -> topic name. Every one carries JSON in std_msgs/String, latched."""

    @abstractmethod
    def on_message(self, slot: str, doc) -> None:
        """One parsed message of `slot`. A malformed one changes nothing."""

    @abstractmethod
    def skills(self) -> dict:
        """name -> SkillDescriptor, exactly the ones announced now."""

    @abstractmethod
    def status(self, skill: str) -> dict:
        """What the skill last reported about itself; {} when nothing."""


@SKILL_SOURCES.register("orchestrator")
class OrchestratorSource(SkillSource):
    """A host with one orchestrator that latches two JSON documents:

    catalogue   {"skills": [{name, description, params, objects, ...}]}
    state       {running, paused, recipe, step_index, steps: [{skill, params, state, cause,
                 elapsed_s}], outcome: {success, cause}, skills: {name: {status: {...}}}}
                 (a step's state: pending | running | ok | failed | skipped)

    The state covers every way a skill is started (a direct goal, a recipe step), which a
    skill's own action topics do not.

    In a recipe the next step starts the moment one ends. The ended run is held for
    `handover_s`, so a monitor ticking slower than that still sees how it ended; the next
    run begins after it.
    """

    heartbeat = "state"
    INJECTED = ("clock",)

    def __init__(self, catalogue: str, state: str, handover_s: float = 2.0, clock=time.monotonic):
        super().__init__()
        self._handover_s, self._clock = handover_s, clock
        self._ended_at = float("-inf")
        self._step = None                     # (recipe, index) of the current run
        self._topics = {"catalogue": catalogue, "state": state}
        self._skills: dict[str, SkillDescriptor] = {}
        self._views: dict = {}
        self._ident = None

    @staticmethod
    def config_problems(cfg) -> list[str]:
        out = [f"{k}: {cfg[k]!r} is not an absolute topic name" for k in ("catalogue", "state")
               if not (isinstance(cfg[k], str) and cfg[k].startswith("/"))]
        hold = cfg.get("handover_s", 0)
        if isinstance(hold, bool) or not isinstance(hold, (int, float)) or hold < 0:
            out.append(f"handover_s: {hold!r} is not a number >= 0")
        return out

    def topics(self) -> dict:
        return dict(self._topics)

    def skills(self) -> dict:
        return dict(self._skills)

    def status(self, skill: str) -> dict:
        view = self._views.get(skill)
        status = view.get("status") if isinstance(view, dict) else None
        return status if isinstance(status, dict) else {}

    def on_message(self, slot, doc) -> None:
        if isinstance(doc, dict):
            {"catalogue": self._on_catalogue, "state": self._on_state}[slot](doc)

    def _on_catalogue(self, doc) -> None:
        if not isinstance(doc.get("skills"), list):
            return
        self._skills = {
            d["name"]: SkillDescriptor(
                name=d["name"], description=str(d.get("description") or ""),
                params=tuple(p for p in d.get("params") or () if isinstance(p, dict)),
                objects=tuple(str(o) for o in d.get("objects") or ()), raw=d)
            for d in doc["skills"] if isinstance(d, dict) and isinstance(d.get("name"), str) and d["name"]}

    def _on_state(self, doc) -> None:
        if isinstance(doc.get("skills"), dict):
            self._views = doc["skills"]
        step = self._running_step(doc)
        if step is None:
            return self._end(doc)
        elapsed = step.get("elapsed_s")
        elapsed = float(elapsed) if isinstance(elapsed, (int, float)) else 0.0
        ident = json.dumps([doc.get("recipe"), doc.get("step_index"), step["skill"], step.get("params")],
                           sort_keys=True, default=str)
        paused = bool(doc.get("paused"))
        if self.run is not None and self.run.running:
            # The state carries no run id. The same step with a clock that went back is a new run.
            if ident == self._ident and elapsed >= self.run.elapsed_s:
                self.run = replace(self.run, paused=paused, elapsed_s=elapsed)
                return
            self._end(doc)
        if self._clock() - self._ended_at < self._handover_s:
            return
        self._ident, self._step = ident, (doc.get("recipe"), doc["step_index"])
        self.run = SkillRun(step["skill"], (self.run.seq + 1) if self.run else 1,
                            paused=paused, elapsed_s=elapsed)

    def _end(self, doc) -> None:
        if self.run is None or not self.run.running:
            return
        result = self._result(doc)
        self._ended_at = self._clock()
        self.run = replace(self.run, running=False, paused=False,
                           success=bool(result.get("success")), cause=str(result.get("cause") or ""))

    def _result(self, doc) -> dict:
        """How the current run ended: its own step says so, else the task's outcome. A task
        that was replaced by another one says neither, and that is not a success."""
        recipe, i = self._step
        steps = doc.get("steps")
        step = steps[i] if isinstance(steps, list) and i < len(steps) else None
        if doc.get("recipe") == recipe and isinstance(step, dict) and step.get("skill") == self.run.skill \
                and step.get("state") in ("ok", "failed"):
            return {"success": step["state"] == "ok", "cause": step.get("cause")}
        outcome = doc.get("outcome")
        return outcome if isinstance(outcome, dict) else {"cause": "replaced or aborted"}

    @staticmethod
    def _running_step(doc):
        """The step that executes now. One still `pending` (waiting for its inputs) does not."""
        steps, i = doc.get("steps"), doc.get("step_index")
        if not doc.get("running") or not isinstance(steps, list) or not isinstance(i, int):
            return None
        step = steps[i] if 0 <= i < len(steps) else None
        if not isinstance(step, dict) or not isinstance(step.get("skill"), str):
            return None
        return step if step.get("state", "running") == "running" else None

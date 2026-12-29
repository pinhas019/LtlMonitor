"""Which skills the robot offers right now, and which one is running.

A `SkillSource` turns a host's own messages into two things the monitor understands: the
live catalogue (`skills()`) and the current run (`run`). It never lists a skill: whatever
the host announces is what exists. Pure: the node subscribes to `topics()` and hands every
parsed JSON message to `on_message`.
"""

from __future__ import annotations

import json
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
    state       {running, paused, recipe, step_index, steps: [{skill, params, elapsed_s}],
                 outcome: {success, cause}, skills: {name: {status: {...}}}}

    The state covers every way a skill is started (a direct goal, a recipe step), which a
    skill's own action topics do not.
    """

    heartbeat = "state"

    def __init__(self, catalogue: str, state: str):
        super().__init__()
        self._topics = {"catalogue": catalogue, "state": state}
        self._skills: dict[str, SkillDescriptor] = {}
        self._views: dict = {}
        self._ident = None

    @staticmethod
    def config_problems(cfg) -> list[str]:
        return [f"{k}: {cfg[k]!r} is not an absolute topic name" for k in ("catalogue", "state")
                if not (isinstance(cfg[k], str) and cfg[k].startswith("/"))]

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
            if self.run is not None and self.run.running:
                outcome = doc.get("outcome") if isinstance(doc.get("outcome"), dict) else {}
                self.run = replace(self.run, running=False, paused=False,
                                   success=bool(outcome.get("success")), cause=str(outcome.get("cause") or ""))
            return
        elapsed = step.get("elapsed_s")
        elapsed = float(elapsed) if isinstance(elapsed, (int, float)) else 0.0
        ident = json.dumps([doc.get("recipe"), doc.get("step_index"), step["skill"], step.get("params")],
                           sort_keys=True, default=str)
        paused = bool(doc.get("paused"))
        # The state carries no run id. The same step with a clock that went back is a new run.
        same = (self.run is not None and self.run.running and ident == self._ident
                and elapsed >= self.run.elapsed_s)
        if same:
            self.run = replace(self.run, paused=paused, elapsed_s=elapsed)
        else:
            self._ident = ident
            self.run = SkillRun(step["skill"], (self.run.seq + 1) if self.run else 1,
                                paused=paused, elapsed_s=elapsed)

    @staticmethod
    def _running_step(doc):
        steps, i = doc.get("steps"), doc.get("step_index")
        if not doc.get("running") or not isinstance(steps, list) or not isinstance(i, int):
            return None
        step = steps[i] if 0 <= i < len(steps) else None
        return step if isinstance(step, dict) and isinstance(step.get("skill"), str) else None

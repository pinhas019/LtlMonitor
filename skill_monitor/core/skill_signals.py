"""What the skills report about themselves, as sensor keys a rule can be written over.

Two groups of keys, next to the robot's own sensors:

    skill_*              the current run, the same for every skill
    <skill>__<field>     every scalar field of that skill's own status, found at run time

This is the skill's OWN account of itself, and each key's doc says so: a spec that has a
sensor for something should prefer the sensor.
"""

from __future__ import annotations

import re
import time

from skill_monitor.core.skill_source import SkillSource

SOURCE_ID = "skills"
SEP = "__"
MAX_DEPTH = 3
MAX_VALUES = 12

# key -> (doc, value before any run). `SCENES` are the moments of a run a spec is tried on.
RUN_KEYS = {
    "skill_running": ("bool, True while the skill executes.", False),
    "skill_paused": ("bool, True while the run is paused; its clock stands still.", False),
    "skill_ended": ("bool, True once the run has finished, whatever the result.", False),
    "skill_success": ("bool, True once the run finished and the skill reported success. "
                      "Meaningful only together with skill_ended.", False),
    "skill_cause": ("string, why the run finished, in the skill's words; '' while it runs.", ""),
    "skill_elapsed_s": ("float, seconds since the run started, paused time taken out.", 0.0),
    "skill_unchanged_s": ("float, seconds since anything in the running skill's own status last "
                          "changed. Grows while a skill hangs; 0.0 while paused.", 0.0),
}
SCENES = {
    "started": {"skill_running": True, "skill_ended": False, "skill_success": False},
    "succeeded": {"skill_running": False, "skill_ended": True, "skill_success": True},
    "failed": {"skill_running": False, "skill_ended": True, "skill_success": False},
}
SELF_REPORTED = "Reported by the skill about itself, not measured."


def flatten(status, prefix: str, depth: int = MAX_DEPTH) -> dict:
    """{key: scalar} for every scalar (or null) in a status, nested objects included."""
    out = {}
    for name, value in (status or {}).items():
        key = prefix + re.sub(r"[^A-Za-z0-9_]", "_", str(name))
        if isinstance(value, dict):
            if depth > 1:
                out.update(flatten(value, key + "_", depth - 1))
        elif value is None or isinstance(value, (bool, int, float, str)):
            out[key] = value
    return out


def prefix_of(skill: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", skill) + SEP


def visible(schema: dict, skill: str) -> dict:
    """The part of a robot's schema a spec for `skill` may use: every robot sensor, the run
    keys, and this skill's own status fields, never another skill's."""
    return {k: v for k, v in schema.items() if SEP not in k or k.startswith(prefix_of(skill))}


class SkillSignals:
    def __init__(self, source: SkillSource, clock=time.monotonic):
        self.source = source
        self._clock = clock
        self._fields: dict[str, list] = {}      # key -> distinct values seen, oldest first
        self._last = None
        self._changed_at = clock()

    def update(self) -> bool:
        """Read the source after a message. True when a new key appeared (the schema grew)."""
        grew = False
        for skill in self.source.skills():
            for key, value in flatten(self.source.status(skill), prefix_of(skill)).items():
                grew |= key not in self._fields
                seen = self._fields.setdefault(key, [])
                if value is not None and value not in seen and len(seen) < MAX_VALUES:
                    seen.append(value)
        run = self.source.run
        now = (run.seq, run.paused, self.source.status(run.skill)) if run else None
        if now != self._last:
            self._last, self._changed_at = now, self._clock()
        return grew

    def schema(self) -> dict:
        out = {k: {"doc": f"{doc} {SELF_REPORTED}", "default": default,
                   "scenes": {scene: v.get(k, default) for scene, v in SCENES.items()}}
               for k, (doc, default) in RUN_KEYS.items()}
        for key, seen in sorted(self._fields.items()):
            out[key] = {"doc": f"{self._kind(seen)} {SELF_REPORTED}", "default": None}
            if seen and all(isinstance(v, str) for v in seen):
                out[key]["seen"] = list(seen)
        return out

    @staticmethod
    def _kind(seen) -> str:
        if not seen:
            return "unknown type, null so far."
        kind = {bool: "bool", int: "number", float: "number", str: "string"}[type(seen[0])]
        examples = ", ".join(repr(v) for v in seen)
        return f"{kind}, may be null. Values seen so far: {examples}."

    def values(self) -> dict:
        run = self.source.run
        out = {k: default for k, (_, default) in RUN_KEYS.items()}
        if run is not None:
            still = run.running and not run.paused
            out.update(
                skill_running=run.running, skill_paused=run.paused, skill_ended=run.ended,
                skill_success=run.success, skill_cause=run.cause, skill_elapsed_s=run.elapsed_s,
                skill_unchanged_s=round(self._clock() - self._changed_at, 1) if still else 0.0)
        out.update(dict.fromkeys(self._fields))
        for skill in self.source.skills():
            now = flatten(self.source.status(skill), prefix_of(skill))
            out.update({k: v for k, v in now.items() if k in self._fields})
        return out

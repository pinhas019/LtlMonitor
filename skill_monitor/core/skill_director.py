"""Every discovered skill gets a spec; the running one gets its spec loaded.

Event driven: `refresh()` after anything about the skills changed, `on_spec` when a spec
request is answered, `on_spec_status` when the monitor answers a push. No ROS and no model
here; every effect is an injected callable.

Rules:
  * a spec is requested when a skill (or what it can be observed by) is new, not when it
    starts: writing one takes many seconds
  * a run is judged by its own spec or by none. Without one the monitor is paused, never
    left on the previous skill's spec
  * a running skill's spec is never replaced under it
  * what is sent to the monitor is sent again until it answers: it may not be up yet
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass

from skill_monitor.core.skill_signals import visible
from skill_monitor.core.skill_source import SkillDescriptor, SkillSource

GENERATING, READY, FAILED = "generating", "ready", "failed"


@dataclass(frozen=True)
class SpecRequest:
    skill: SkillDescriptor
    schema: dict
    tick_hz: float

    @property
    def key(self) -> str:
        """Same skill, same observable fields -> same spec. Values seen so far are left out:
        they grow during a run and would ask for a new spec each time."""
        about = [self.skill.name, self.skill.description, self.skill.params, self.skill.objects,
                 sorted(self.schema), self.tick_hz]
        return hashlib.sha256(json.dumps(about, sort_keys=True, default=str).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class SpecResult:
    spec: dict | None = None
    problems: tuple = ()
    origin: str = ""
    #: The spec could not be asked for (no network, no key): worth asking again later.
    retry: bool = False


@dataclass
class _Entry:
    key: str = ""
    state: str = GENERATING
    spec: dict | None = None
    origin: str = ""
    problems: tuple = ()
    retry_at: float | None = None


class SkillDirector:
    def __init__(self, source: SkillSource, request, load, pause, report,
                 settle_s: float, retry_s: float, clock=time.monotonic, resend_s: float = 5.0):
        self.source = source
        self._request, self._load, self._pause, self._report = request, load, pause, report
        self._settle_s, self._retry_s, self._clock, self._resend_s = settle_s, retry_s, clock, resend_s
        self._schema: dict = {}
        self._tick_hz = 1.0
        self._entries: dict[str, _Entry] = {}
        self._judged: int | None = None       # the run whose spec is loaded
        self._loading: int | None = None      # ...and the one whose spec the monitor is checking
        self._unanswered = None               # (kind, send, when) of the last thing sent
        self._closed: int | None = None       # the run the monitor was paused for
        self._ended_at: float | None = None
        self._sent = None

    # -- events ---------------------------------------------------------------

    def on_adapter(self, schema: dict, tick_hz: float) -> None:
        self._schema, self._tick_hz = dict(schema), tick_hz
        self.refresh()

    def on_spec(self, skill: str, key: str, result: SpecResult) -> None:
        entry = self._entries.get(skill)
        if entry is None or entry.key != key:
            return                            # the skill left, or changed while this was written
        if result.spec is not None and not result.problems:
            entry.state, entry.spec, entry.origin = READY, result.spec, result.origin
            entry.problems, entry.retry_at = (), None
        else:
            entry.state, entry.problems = FAILED, tuple(result.problems)
            entry.retry_at = self._clock() + self._retry_s if result.retry else None
        self.refresh()

    def wants(self, skill: str, key: str) -> bool:
        """False once a queued request was overtaken by a newer one, or its skill left."""
        entry = self._entries.get(skill)
        return entry is not None and entry.key == key and entry.state == GENERATING

    def on_monitor_status(self, state: str, started: bool) -> None:
        """`started`: the monitor has just come up, so nothing sent before counts."""
        if started:
            self._judged = self._closed = self._unanswered = None
            self.refresh()
        elif state == "paused" and self._unanswered and self._unanswered[0] == "pause":
            self._unanswered = None

    def on_spec_status(self, ok: bool, skill: str, problems) -> None:
        """The monitor's answer. Refused = it still holds the previous spec, so stop it."""
        if self._unanswered and self._unanswered[0] == "load":
            self._unanswered = None
        run = self.source.run
        if run is None or skill != run.skill or self._loading != run.seq:
            return
        self._loading = None
        if not ok:
            self._entries[skill].state = FAILED
            self._entries[skill].spec = None
            self._entries[skill].problems = tuple(problems)
            self._judged = None
            self._stop(run.seq)
        self._publish()

    def refresh(self) -> None:
        if self._schema:                      # nothing can be written before the sensors are known
            self._discover()
            self._follow_run()
            if self._unanswered and self._clock() - self._unanswered[2] >= self._resend_s:
                self._tell(*self._unanswered[:2])
        self._publish()

    def _tell(self, kind: str, send) -> None:
        self._unanswered = (kind, send, self._clock())
        send()

    # -- what they do ---------------------------------------------------------

    def _discover(self) -> None:
        skills = self.source.skills()
        for gone in set(self._entries) - set(skills):
            del self._entries[gone]
        run = self.source.run
        for name, skill in skills.items():
            request = SpecRequest(skill, visible(self._schema, name), self._tick_hz)
            entry = self._entries.get(name)
            due = entry is not None and entry.retry_at is not None and self._clock() >= entry.retry_at
            if entry is not None and entry.key == request.key and not due:
                continue
            if entry is not None and entry.spec and run is not None and run.running and run.skill == name:
                continue                      # its fields grow while it runs; look again after
            entry = self._entries.setdefault(name, _Entry())
            entry.key, entry.state, entry.retry_at, entry.problems = request.key, GENERATING, None, ()
            self._request(request)

    def _follow_run(self) -> None:
        run = self.source.run
        if run is None:
            return self._stop(0)
        if run.running:
            self._ended_at = None
            if self._judged == run.seq:
                return
            entry = self._entries.get(run.skill)
            if entry is None or entry.spec is None:
                return self._stop(run.seq)
            self._judged = self._loading = run.seq
            self._closed = None
            spec, origin = {**entry.spec, "skill_name": run.skill}, entry.origin
            self._tell("load", lambda: self._load(spec, origin))
        else:
            # The monitor still has to see the end: the last observation arrives after it.
            self._ended_at = self._clock() if self._ended_at is None else self._ended_at
            if self._clock() - self._ended_at >= self._settle_s:
                self._stop(run.seq)

    def _stop(self, seq: int) -> None:
        if self._closed != seq:
            self._closed = seq
            self._tell("pause", self._pause)

    # -- what it says ---------------------------------------------------------

    def snapshot(self) -> dict:
        run = self.source.run
        return {
            "skills": [{"name": n, "state": e.state, "monitorable": e.spec is not None,
                        "origin": e.origin, "problems": list(e.problems)}
                       for n, e in sorted(self._entries.items())],
            "run": None if run is None else {
                "skill": run.skill, "seq": run.seq, "running": run.running,
                "success": run.success, "cause": run.cause, "monitored": self._judged == run.seq},
        }

    def _publish(self) -> None:
        now = self.snapshot()
        if now != self._sent:
            self._sent = now
            self._report(now)

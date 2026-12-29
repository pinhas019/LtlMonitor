"""The execution-phase state machine, without ROS.

Moved out of `backend/monitor_node.py` so the live monitor and the offline episode
runner (`sim/episodes.py`) step the SAME machine: a phase the viewer shows for a recorded
episode is the phase the monitor would have been in. The node keeps its old attribute
names (`phase_idx`, `phase_step_count`, ...) as views onto one of these.
"""

from __future__ import annotations

import re

from skill_monitor.core import manifest as manifest_mod

_LTL_OPS = re.compile(r'\b(G|F|X)\s*\(')
PHASE_VIOLATION_LIMIT = manifest_mod.PHASE_VIOLATION_LIMIT


#: What `step` returns on the one tick the last phase is left.
DONE = "Done"


def sanitize_condition(condition: str) -> str:
    """Translate LTL/C-style boolean syntax to Python-eval-compatible syntax.

    Handles: && → and, || → or, ! → not, G/F/X(...) → (...).
    """
    # Strip LTL temporal operators iteratively (handles nesting like G(F(x)))
    prev = None
    while prev != condition:
        prev = condition
        condition = _LTL_OPS.sub('(', condition)
    condition = condition.replace('&&', ' and ')
    condition = condition.replace('||', ' or ')
    condition = re.sub(r'!(?!=)', 'not ', condition)
    return condition


def phase_fault_entry(
    *,
    phase: str,
    kind: str,
    category: str | None,
    expression: str,
    reason: str,
    recoverable: bool,
) -> dict:
    """A phase-machine fault in the shape `verdict.failure_modes` wants.

    The phase machine is the monitor's second fault detector and, until now, the silent
    one: `failure_modes` came only from the spec's *named* modes, so a phase invariant
    breach halted this process while the token it published said CONTINUE. All three
    phases in the shipped G1 spec declare `invariant_fault_category: "SAFETY"`, and P5
    is contracted to obey the token and nothing else -- so a compliant supervisor had no
    reason to stop the robot. G1's named modes cover the same ground by coincidence;
    TIMEOUT and precondition faults have no such cover.

    `name` is synthesised, since a spec names its own failure modes but not its phase
    faults, and is stable per (phase, kind) so a consumer can key on it. `reason`,
    `expression` and `recoverable` ride along for the node's own use; the wire builder
    reads only name/fault_category/status.
    """
    return {
        "name": f"phase:{phase}:{kind}",
        "fault_category": category,
        "status": "VIOLATED",
        "reason": reason,
        "expression": expression,
        "recoverable": recoverable,
    }


def _quiet(_msg: str) -> None:
    pass


class PhaseMachine:
    """Where the run is among the spec's `execution_phases`, one observation at a time."""

    def __init__(self, info=_quiet, warn=_quiet):
        self.info, self.warn = info, warn
        self.reset()

    def reset(self) -> None:
        self.idx = -1
        self.step_count = 0
        self.violation_count = 0
        self.guard_values: dict = {}

    def step(self, phases, observation: dict) -> tuple[str, dict | None]:
        """
        Advance the phase state machine one step.

        Returns
        -------
        (phase_name, fault)

        `fault` is None when no failure occurred, else the dict `phase_fault_entry`
        builds: a `verdict.failure_modes` row with the reason, the condition it came
        from and whether it is recoverable carried alongside.

        recoverable=True  → enter IDLE (e.g. progress violations, awaitable)
        recoverable=False → halt  (e.g. invariant, timeout, precondition), subject to
                            the intervention token -- see the node's `_advance`.

        Every guard this consults is recorded in `self.guard_values`, keyed by
        (phase index, guard name), so `verdict.phase_guards` can publish the truth the
        machine *acted on* rather than a second evaluation of the same expression. The
        recording is a side effect of `_eval` and of nothing else: a guard this method
        short-circuits past is absent from the dict, and absent means `null` on the wire.
        """
        self.guard_values = {}
        if not phases:
            return "Idle", None

        def _eval(raw: str, default: bool, guard: tuple[int, str] | None = None) -> bool:
            try:
                value = bool(eval(sanitize_condition(raw), {"__builtins__": {}}, observation))
            except Exception:
                # Not recorded, deliberately. The expression decided nothing -- an AP it
                # reads was in `unknown_aps`, or it is malformed -- and the machine is
                # falling back on `default`. Publishing `default` as this guard's value
                # would claim the spec's condition said something it never got to say.
                return default
            if guard is not None:
                self.guard_values[guard] = value
            return value

        def _enter_phase(idx: int) -> tuple[str, dict] | None:
            """Try to enter phase[idx]; return the failure if the precondition fails."""
            p = phases[idx]
            self.idx = idx
            self.step_count = 0
            self.violation_count = 0
            self.info(f"Phase enter: '{p['phase']}'")
            precond = p.get("precondition", "")
            if precond and not _eval(precond, True, (idx, "precondition")):
                return (
                    p["phase"],
                    phase_fault_entry(
                        phase=p["phase"],
                        kind="precondition",
                        category=p.get("precondition_fault_category", "PRECONDITION"),
                        expression=precond,
                        reason=(
                            f"Precondition not met on entry to phase "
                            f"'{p['phase']}': {precond}"
                        ),
                        recoverable=False,
                    ),
                )
            return None

        # ── Idle → enter phase 0 ──────────────────────────────────
        if self.idx < 0:
            p0 = phases[0]
            enter = p0.get("enter_condition") or p0.get("condition", "False")
            if _eval(enter, False, (0, "enter_condition")):
                fail = _enter_phase(0)
                if fail:
                    return fail

        if self.idx < 0:
            return "Idle", None

        idx   = self.idx
        p     = phases[idx]
        name  = p["phase"]
        limit = p.get("progress_violation_limit", PHASE_VIOLATION_LIMIT)

        # ── Hard invariant (immediate failure) ────────────────────
        invariant = p.get("invariant", "")
        if invariant and not _eval(invariant, True, (idx, "invariant")):
            return (
                name,
                phase_fault_entry(
                    phase=name,
                    kind="invariant",
                    category=p.get("invariant_fault_category", "INVARIANT"),
                    expression=invariant,
                    reason=f"Invariant violated in phase '{name}': {invariant}",
                    recoverable=False,
                ),
            )

        # ── Timing: max_steps ─────────────────────────────────────
        timing    = p.get("timing_bounds", {})
        max_steps = timing.get("max_steps")
        if max_steps is not None and self.step_count >= max_steps:
            return (
                name,
                phase_fault_entry(
                    phase=name,
                    kind="timeout",
                    category="TIMEOUT",
                    # A timeout is counted in ticks, not sensed: no condition was
                    # evaluated, so no sensor's freshness bears on it.
                    expression="",
                    reason=(
                        f"Phase '{name}' timed out: {self.step_count} steps "
                        f"elapsed (max={max_steps})"
                    ),
                    recoverable=False,
                ),
            )

        # ── Progress condition (counted violations) ───────────────
        progress_condition = p.get("progress_condition", "True")
        if not _eval(progress_condition, True, (idx, "progress_condition")):
            self.violation_count += 1
            self.warn(f"Phase '{name}' progress violation {self.violation_count}/{limit}")
            if self.violation_count >= limit:
                return (
                    name,
                    phase_fault_entry(
                        phase=name,
                        kind="progress",
                        category="PROGRESS",
                        expression=progress_condition,
                        reason=(
                            f"Phase '{name}' progress conditions violated {limit} "
                            f"consecutive step(s)"
                        ),
                        recoverable=True,  # await new skill execution
                    ),
                )
        else:
            if self.violation_count > 0:
                self.info(f"Phase '{name}' progress restored")
            self.violation_count = 0

        # ── Exit condition (respects min_steps) ───────────────────
        # `and` short-circuits, so below min_steps the exit condition is never
        # evaluated -- and never recorded. That is the honest report: the machine did
        # not ask whether it could leave, so the wire says `null` rather than `false`.
        min_steps = timing.get("min_steps", 0)
        if self.step_count >= min_steps and _eval(
            p.get("exit_condition", "False"), False, (idx, "exit_condition")
        ):
            next_idx = self.idx + 1
            if next_idx < len(phases):
                np_ = phases[next_idx]
                np_enter = np_.get("enter_condition") or np_.get("condition", "True")
                if _eval(np_enter, True, (next_idx, "enter_condition")):
                    self.info(f"Phase: '{name}' → '{np_['phase']}'")
                    fail = _enter_phase(next_idx)
                    if fail:
                        return fail
            else:
                self.info(f"Phase '{name}' complete — all phases done")
                self.idx = -1
                self.step_count = 0
                return DONE, None

        self.step_count += 1
        if 0 <= self.idx < len(phases):
            return phases[self.idx]["phase"], None
        return "Idle", None

"""Every check a machine-written spec passes before a monitor runs it.

`spec_contract` asks whether a spec talks about things that exist. A model's spec can pass
that and still be useless or dangerous, so this adds:

    safe        rules and conditions are `eval`ed: only comparisons, boolean and arithmetic
                operators over names and constants. No call, attribute or subscript.
    decidable   every proposition has a rule (one without asks a model on every tick)
    honest      a string compared with a skill's status field is one that was seen there
    nominal     a healthy robot breaks nothing when the skill starts or succeeds, and a
                failed run is not a success. This is what catches an inverted rule such as
                `G(!robot_is_safe)`, or an invariant `skill_running` that the end breaks
    complete    at least one formula, and an end for success and for failure

All messages are written for the model that repairs the spec.
"""

from __future__ import annotations

import ast
import re

from skill_monitor.core import manifest, spec_contract
from skill_monitor.core.phase_machine import sanitize_condition

_ALLOWED = (
    ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub, ast.UAdd,
    ast.Compare, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn,
    ast.Is, ast.IsNot, ast.BinOp, ast.Add, ast.Sub, ast.Mult, ast.Div,
    ast.Name, ast.Load, ast.Constant, ast.List, ast.Tuple, ast.Set,
)
GUARDS = ("enter_condition", "precondition", "invariant", "progress_condition", "exit_condition")
_TEMPORAL = re.compile(r"\b[GFXURWM]\b")
MAX_EXPR = 500


def _parse(expr: str):
    """The expression's tree, or a string saying why it is refused."""
    if len(expr) > MAX_EXPR:
        return f"is longer than {MAX_EXPR} characters"
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except (SyntaxError, ValueError, RecursionError) as exc:
        return f"is not a Python expression ({exc.__class__.__name__})"
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and any(
                isinstance(op, (ast.Is, ast.IsNot)) and not (isinstance(c, ast.Constant) and c.value is None)
                for op, c in zip(node.ops, node.comparators)):
            return "uses `is` with something other than None; use =="
        if not isinstance(node, _ALLOWED):
            return (f"uses {type(node).__name__}; only comparisons, and/or/not and arithmetic "
                    f"over names and constants are allowed")
    return tree


def _value(expr: str, names: dict):
    """True / False, or None when it cannot be decided from `names`."""
    tree = _parse(expr)
    if isinstance(tree, str):
        return None
    try:
        return bool(eval(compile(tree, "<spec>", "eval"), {"__builtins__": {}}, dict(names)))
    except Exception:
        return None


def _conditions(spec: dict):
    """(label, expression) of every Python condition the monitor evaluates."""
    for phase in spec.get("execution_phases") or []:
        for guard in GUARDS:
            if phase.get(guard):
                yield f"phase '{phase.get('phase')}' {guard}", phase[guard]
    for end in ("terminal_success", "terminal_failure"):
        cond = (spec.get(end) or {}).get("condition")
        if cond:
            yield end, cond


def _always(formula: str) -> str | None:
    """`p` as Python when the formula is `G(p)` with no temporal operator in p, else None."""
    m = re.fullmatch(r"\s*G\s*\((.*)\)\s*", formula, re.DOTALL)
    if not m or _TEMPORAL.search(m.group(1)) or "<->" in m.group(1):
        return None
    body, depth = m.group(1), 0
    for ch in body:                                   # `G(a) || (b)` is not `G(...)`
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if depth < 0:
            return None
    if body.count("->") > 1 or ("->" in body and _depth_at(body, body.index("->")) != 0):
        return None
    if "->" in body:
        left, right = body.split("->")
        body = f"(!({left})) || ({right})"
    body = body.replace("&&", " and ").replace("||", " or ")
    return re.sub(r"!(?!=)", " not ", body).strip()


def _depth_at(text: str, i: int) -> int:
    return text[:i].count("(") - text[:i].count(")")


def scene_values(schema: dict, scene: str, run_only: bool = False) -> dict:
    """The sensors of a healthy robot in one scene of a run: a key's own value for the scene,
    else its default, null included (a skill's status field may be null at any time).
    `run_only` keeps the run's own keys: a default says nothing about where a run ended."""
    out = {}
    for key, meta in schema.items():
        meta = meta if isinstance(meta, dict) else {}
        scenes = meta.get("scenes") or {}
        if scene in scenes:
            out[key] = scenes[scene]
        elif not run_only and "default" in meta:
            out[key] = meta["default"]
    return out


def unsafe_expressions(spec: dict) -> list[str]:
    """Every rule or condition that is not a plain comparison over names and constants. The
    monitor asks this of whatever is pushed to it. Never raises."""
    try:
        exprs = [(f"the rule of atomic proposition '{ap}'", rule)
                 for ap, desc in (spec.get("atomic_propositions") or {}).items()
                 if (rule := spec_contract.rule_of(desc)) is not None] + list(_conditions(spec))
        return [f"{label} {bad}: {expr[:80]!r}" for label, expr in exprs
                if isinstance(bad := _parse(sanitize_condition(expr)), str)]
    except Exception as exc:                  # wrong shapes: a list for an object, a number for a rule
        return [f"the specification does not have the required shape ({type(exc).__name__}: {exc})"]


def _undecidable(spec) -> list[str]:
    return [f"atomic proposition '{ap}' has no rule; write \"True when <expression>. <meaning>.\""
            for ap, desc in spec["atomic_propositions"].items() if spec_contract.rule_of(desc) is None]


def _unseen_literals(spec, schema) -> list[str]:
    out = []
    for ap, desc in spec["atomic_propositions"].items():
        for node in ast.walk(_parse(spec_contract.rule_of(desc))):
            if not isinstance(node, ast.Compare):
                continue
            sides = [node.left, *node.comparators]
            text = {c.value for side in sides for c in ast.walk(side)
                    if isinstance(c, ast.Constant) and isinstance(c.value, str)}
            for side in sides:
                seen = (schema.get(side.id) or {}).get("seen") if isinstance(side, ast.Name) else None
                if seen is not None and (new := sorted(text - set(seen))):
                    out.append(f"atomic proposition '{ap}' compares {side.id} with {new}, which it has never "
                               f"reported (seen: {seen}); use a seen value or one of the skill_* fields")
    return out


def _ap_values(spec, sensors: dict) -> dict:
    return {ap: v for ap, desc in spec["atomic_propositions"].items()
            if (v := _value(spec_contract.rule_of(desc), sensors)) is not None}


def _samples(schema: dict, scene: str):
    """(what is special, sensors) of healthy robots in a scene: the usual one, then one per
    value the schema lists under `normal`. A default alone misleads: a planner defaults to
    MANUAL, and a rule that forbids AUTOMATIC would look sound."""
    usual = scene_values(schema, scene)
    yield "", usual
    for key, meta in schema.items():
        for value in (meta.get("normal") if isinstance(meta, dict) else None) or []:
            if value != usual.get(key):
                yield f" with {key} = {value!r}, which is normal,", {**usual, key: value}


def _opposite(formula: str) -> str:
    inner = re.fullmatch(r"\s*G\s*\((.*)\)\s*", formula, re.DOTALL).group(1).strip()
    bare = re.fullmatch(r"!\s*\(?\s*(\w+)\s*\)?", inner)
    return bare.group(1) if bare else f"!({inner})" if not re.fullmatch(r"\w+", inner) else f"!{inner}"


def _not_nominal(spec, schema) -> list[str]:
    everything = dict.fromkeys(spec["atomic_propositions"], False)
    healthy = [(f"{when}{special}", aps, {**everything, **aps})
               for scene, when in (("started", "has started the skill"), ("succeeded", "has just succeeded"))
               for special, sensors in _samples(schema, scene) for aps in [_ap_values(spec, sensors)]]

    def broken(body, in_formula):
        """The first healthy robot that breaks `body`. An automaton reads an undecided
        proposition as False; a phase guard skips it."""
        return next((when for when, aps, padded in healthy
                     if _value(body, padded if in_formula else aps) is False), None)

    out, told = [], set()
    for section in ("ltl_formulas", "named_failure_modes"):
        for entry in spec.get(section) or []:
            formula = entry["formula"]
            body = _always(formula)
            if body is None or formula in told or (when := broken(body, True)) is None:
                continue
            told.add(formula)
            if all(_value(body, aps) is None for _, aps, _ in healthy):
                hint = "It reads a field that may be null, which counts as false: allow for `is None` in the rule"
            elif broken(f"not ({body})", True) is None:
                hint = f"It is inverted: write G({_opposite(formula)})"
            else:
                hint = "It does not always hold: remove it"
            out.append(f"'{entry.get('name')}' = {formula} is violated for a healthy robot that {when}. {hint}")
    for phase in spec.get("execution_phases") or []:
        if phase.get("invariant") and (when := broken(phase["invariant"], False)):
            out.append(f"the invariant of phase '{phase.get('phase')}' is false for a healthy robot that {when}")
    ends = {end: (spec.get(end) or {}).get("condition") for end in ("terminal_success", "terminal_failure")}
    started = _ap_values(spec, scene_values(schema, "started"))
    out += [f"{end} already holds when the skill has just started" for end, c in ends.items() if _value(c, started)]
    for scene, wrong in (("succeeded", "terminal_failure"), ("failed", "terminal_success")):
        if _value(ends[wrong], _ap_values(spec, scene_values(schema, scene, run_only=True))):
            out.append(f"{wrong} holds although the skill {scene}")
    return out


def _incomplete(spec) -> list[str]:
    out = [] if spec.get("ltl_formulas") else ["ltl_formulas is empty; at least one formula is required"]
    return out + [f"{end}.condition is empty" for end in ("terminal_success", "terminal_failure")
                  if not (spec.get(end) or {}).get("condition")]


def problems(spec: dict, schema: dict, compile_formula=None, by_hand: bool = False) -> list[str]:
    """Everything wrong with `spec` on a robot with `schema` ({key: {doc, default, ...}});
    [] = it may run. `compile_formula(formula)` raises on a formula the engine cannot build;
    it is injected because the engine (Spot) is not installed everywhere. `by_hand` leaves out
    the two checks that second-guess the author (honest, nominal). Never raises."""
    try:
        found = (_incomplete(spec) + _undecidable(spec) + unsafe_expressions(spec)
                 + spec_contract.validate(spec, schema) + manifest.fault_category_problems(spec))
        if found:
            return found                      # the checks below read a spec that is well formed
        found = [] if by_hand else _unseen_literals(spec, schema) + _not_nominal(spec, schema)
        for section in ("ltl_formulas", "named_failure_modes"):
            for entry in spec.get(section) or []:
                try:
                    if compile_formula is not None:
                        compile_formula(entry["formula"])
                except Exception as exc:
                    found.append(f"formula {entry['formula']!r} does not compile: {' '.join(str(exc).split())[:200]}")
        return found
    except Exception as exc:                  # wrong shapes: a list for an object, a number for a rule
        return [f"the specification does not have the required shape ({type(exc).__name__}: {exc})"]

"""A spec from a model too small to write one: it only picks what may go wrong, this code
writes the spec.

A small local model picks sensible things to watch, but slips on the notation (undeclared
names, `is True`, G(!good) for G(good)) and repairs a spec by repeating it. So it is asked
for one list, `faults`, each "field, comparison, value". A JSON schema built from the robot's
own fields bounds the answer while it is written, so an unknown field or a text the field
never takes cannot come out. What is the same for every skill (running, ended, succeeded,
hung) is written here.
"""

from __future__ import annotations

import re

from skill_monitor.core import api
from skill_monitor.core.skill_signals import RUN_KEYS, SEP

NUMBER_OPS, OTHER_OPS = ("<", ">"), ("==", "!=")
MAX_FAULTS = 6

PROMPT = """A robot runs a skill while a monitor watches its sensors. Pick the sensor readings that
would mean something is going WRONG while this skill runs.

Skill:
{brief}

Sensor fields:
{fields}

Give 1 to {most} faults, the most important first. A fault is one comparison:
- `field`, `op`, `value`: TRUE when the robot is in trouble, FALSE for the whole of a healthy
  run, its start and its end included. Examples: `tilt` reads 0.0 when level: op ">", value 0.8.
  `battery` reads 100 when full: op "<", value 10. `link_ok` is true when all is well: op "==",
  value false.
- `name`: two or three words for the trouble, such as "tipped over".
- `meaning`: one sentence.
- `fault_category`: SAFETY when people or the robot could be hurt, else INVARIANT for something
  that must hold, or PROGRESS when the skill is only stuck.
Use a field only if it shows trouble by itself. A position, a heading, a goal or a counter does
not. Do not repeat a field.
Ask of every field: does THIS skill use it? A robot that stands still while it works has no use
for its travel planner, whose fields then still show an earlier trip: leave them out. A skill that
handles or approaches something is close to it on purpose: a distance is a fault only when it
means contact.
Whether the skill ended, succeeded or hangs is already watched.
`description`: two sentences on what the skill does and what is watched.
Answer with one JSON object: {{"description": ..., "faults": [{{"name", "field", "op", "value",
"meaning", "fault_category"}}]}}"""

REFUSED = """

A mechanical check on a healthy robot refused these faults. Give others:
{refused}"""


def sensors(schema: dict) -> dict:
    """The measured fields. The skill's own status is left out: what its values mean is a guess,
    and its result and a hang are watched anyway."""
    return {k: v for k, v in schema.items() if k not in RUN_KEYS and SEP not in k}


def _texts(doc: str) -> list[str]:
    """The quoted words of a field's doc; an apostrophe (`planner's`) opens no quote."""
    return sorted({t for t in re.findall(r"(?<!\w)'([^']+)'(?!\w)", doc)})


def _kind(meta: dict) -> str:
    return {bool: "bool", str: "text"}.get(type(meta.get("default")), "number")


def answer_schema(schema: dict) -> dict:
    """What the model may answer: per field, the comparisons and values that make sense."""
    choices = []
    for field, meta in sorted(sensors(schema).items()):
        kind = _kind(meta)
        value = {"number": {"type": "number"}, "bool": {"type": "boolean"},
                 "text": {"enum": _texts(meta.get("doc", ""))}}[kind]
        if value.get("enum") == []:
            continue                              # a text whose values nobody listed
        parts = {"name": {"type": "string", "maxLength": 40}, "field": {"const": field},
                 "op": {"enum": list(NUMBER_OPS if kind == "number" else OTHER_OPS)}, "value": value,
                 "meaning": {"type": "string", "maxLength": 200},
                 "fault_category": {"enum": [c for c in api.FAULT_CATEGORIES if c != "TIMEOUT"]}}
        choices.append({"type": "object", "properties": parts, "required": list(parts),
                        "additionalProperties": False})
    parts = {"description": {"type": "string", "maxLength": 400},
             "faults": {"type": "array", "items": {"anyOf": choices}, "maxItems": MAX_FAULTS}}
    return {"type": "object", "properties": parts, "required": list(parts), "additionalProperties": False}


def _label(fault: dict) -> str:
    # `fault_` keeps it apart from the names below, from Python's words and from LTL's letters
    return "fault_" + (re.sub(r"[^a-z0-9]+", "_", str(fault["name"]).lower()).strip("_") or fault["field"])


def _rule(fault: dict) -> str:
    field, op, value = fault["field"], fault["op"], fault["value"]
    if op in NUMBER_OPS and value and (op == ">") == (value > 0):
        # too far from zero one way is too far the other way: the model names one side of a tilt
        return f"{field} is not None and ({field} > {abs(value)!r} or {field} < {-abs(value)!r})"
    return f"{field} is not None and {field} {op} {value!r}"


def build(skill: str, description: str, faults: list[dict]) -> dict:
    """The spec: the skill's own result and hang, plus one failure mode per fault."""
    aps = {"running": "True when skill_running. The skill is running.",
           "done": "True when skill_ended and skill_success. The skill ended and reported success.",
           "gave_up": "True when skill_ended and not skill_success. The skill ended without success.",
           "hung": "True when skill_hung. The skill's own status stands still."}
    modes = [{"name": "hung", "formula": "G(!hung)", "fault_category": "TIMEOUT",
              "description": "The skill's own status stood still for too long."}]
    for fault in faults:
        name = _label(fault)
        aps[name] = f"True when {_rule(fault)}. {fault['meaning']}"
        modes.append({"name": name, "formula": f"G(!{name})", "fault_category": fault["fault_category"],
                      "description": fault["meaning"]})
    return {"skill_name": skill, "description": description, "atomic_propositions": aps,
            "ltl_formulas": [{"name": "finishes", "formula": "F(running && F(done))"}],
            "named_failure_modes": modes,
            "execution_phases": [{"phase": "Running", "description": "The skill is running.",
                                  "enter_condition": "running", "precondition": "", "invariant": "",
                                  "progress_condition": "", "exit_condition": "done"}],
            "terminal_success": {"condition": "done", "description": "The skill reported success."},
            "terminal_failure": {"condition": "gave_up", "description": "The skill ended without success."}}


def write(skill: str, brief: str, schema: dict, ask, check, attempts: int) -> tuple[dict, list[str]]:
    """(spec, problems). `ask(prompt, answer_schema)` -> dict; `check(spec)` -> problems. Every
    fault is checked by itself and a refused one is left out. The model is asked again only when
    none is left: such a spec would watch nothing but the skill's own word."""
    fields = "\n".join(f"  {k}: {v.get('doc', '')}" for k, v in sorted(sensors(schema).items()))
    prompt = PROMPT.format(brief=brief, fields=fields, most=MAX_FAULTS)
    shape, refused = answer_schema(schema), {}
    for _ in range(attempts):
        told = REFUSED.format(refused="\n".join(f"- {r}: {why}" for r, why in refused.items())) if refused else ""
        answer, kept = ask(prompt + told, shape), {}
        for fault in answer["faults"][:MAX_FAULTS]:
            if found := check(build(skill, "", [fault])):
                refused[_rule(fault)] = found[0]
            else:
                kept.setdefault(fault["field"], fault)
        if kept:
            for rule, why in refused.items():
                print(f"[specs] {skill}: left out `{rule}`: {why}")
            spec = build(skill, str(answer["description"]), list(kept.values()))
            return spec, check(spec)
    return {}, [f"no usable fault: {r}: {why}" for r, why in refused.items()] or ["the model named no fault"]

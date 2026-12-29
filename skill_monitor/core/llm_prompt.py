"""Every text this system sends to a language model, built in one place, without I/O.

Two prompts, both GENERATED from the spec rather than written per skill:

* `text_prompt` -- the evaluator's fallback for an AP that has no "True when <expr>"
  rule: the sensor values as text, one true/false per AP. (Moved verbatim from
  `backend/evaluator_node.py`, which now calls it.)
* `vision_request` -- the camera APs (`spec["vision_aps"]`): the head-camera frame plus
  one question per AP, answered as structured JSON against `vision_schema`. Each AP is
  "true", "false" or "cannot_tell"; "cannot_tell" maps to the AP being UNKNOWN, never to
  a guess.

The viewer renders both for any tick of a recorded episode, so the operator reads the
exact text the model would get.

ponytail: `vision_request` is built, shown and tested, and NOT sent: nothing in this
repo calls a vision model yet. The request body follows OpenAI Chat Completions with a
`json_schema` response format; check it against the current API reference before the
first real call.
"""

from __future__ import annotations

from skill_monitor.core import spec_contract


def rule_less_aps(spec: dict) -> list[str]:
    """APs the evaluator cannot compute from sensor values: no "True when" rule."""
    return [ap for ap, desc in spec.get("atomic_propositions", {}).items()
            if spec_contract.rule_of(desc) is None]


def text_prompt(*, skill: str, description: str, phase: str, sensor_eval: dict,
                llm_aps: list, ap_descriptions: dict,
                terminal_success: dict | None = None,
                terminal_failure: dict | None = None) -> str:
    """The evaluator's prompt for rule-less APs, exactly as it is sent."""
    terminal_success = terminal_success or {}
    terminal_failure = terminal_failure or {}
    terminal_section = ""
    if terminal_success.get("description") or terminal_failure.get("description"):
        terminal_section = (
            f"\nTerminal conditions:\n"
            f"  SUCCESS when: {terminal_success.get('description','N/A')}\n"
            f"  FAILURE when: {terminal_failure.get('description','N/A')}\n"
        )
    ap_lines = "\n".join(
        f'  "{ap}": {ap_descriptions.get(ap,"No description.")}' for ap in llm_aps
    )
    sensor_lines = "\n".join(f"  {k} = {v}" for k, v in sensor_eval.items())
    return f"""You are evaluating atomic propositions for a robot skill monitor.

Skill: {skill} — {description}
Phase: {phase}
{terminal_section}
Current sensor readings:
{sensor_lines}

Evaluate each proposition to true or false using the sensor values above.

{ap_lines}

Reply with ONLY a JSON object. No markdown, no explanation.
"""


ANSWERS = ("true", "false", "cannot_tell")


def vision_schema(aps: list) -> dict:
    """The JSON schema the vision model's answer must satisfy: one enum per AP."""
    return {
        "type": "object",
        "properties": {ap: {"type": "string", "enum": list(ANSWERS)} for ap in aps},
        "required": list(aps),
        "additionalProperties": False,
    }


def vision_text(spec: dict, phase: str) -> str:
    """The instruction that goes with the frame, generated from the spec's own prose."""
    aps = spec.get("vision_aps", [])
    descs = spec.get("atomic_propositions", {})
    lines = "\n".join(f'- "{ap}": {descs.get(ap, "")}' for ap in aps)
    return (
        f"You see one frame from the head camera of a humanoid robot performing the "
        f"skill \"{spec.get('skill_name', '')}\".\n"
        f"Skill: {spec.get('vision_context') or spec.get('description', '')}\n"
        f"Current phase (from the robot's own monitor): {phase}\n\n"
        f"For each statement below answer \"true\", \"false\", or \"cannot_tell\" about "
        f"THIS frame only. Answer \"cannot_tell\" when the object is out of view, "
        f"occluded, or the frame does not settle it -- never guess.\n\n"
        f"{lines}\n"
    )


def vision_request(spec: dict, phase: str, image_url: str, model: str) -> dict:
    """The request body for one frame: text + image in, schema-constrained JSON out."""
    aps = spec.get("vision_aps", [])
    return {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system",
             "content": "You are a careful visual inspector for a robot runtime monitor. "
                        "You report only what the image shows."},
            {"role": "user", "content": [
                {"type": "text", "text": vision_text(spec, phase)},
                {"type": "image_url", "image_url": {"url": image_url, "detail": "low"}},
            ]},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "vision_aps", "strict": True,
                            "schema": vision_schema(aps)},
        },
    }


def parse_vision_answer(answer: dict, aps: list) -> tuple[dict, list]:
    """(values, unknown): "cannot_tell", a missing AP or anything off-schema is unknown."""
    values, unknown = {}, []
    for ap in aps:
        v = answer.get(ap) if isinstance(answer, dict) else None
        if v == "true":
            values[ap] = True
        elif v == "false":
            values[ap] = False
        else:
            unknown.append(ap)
    return values, unknown

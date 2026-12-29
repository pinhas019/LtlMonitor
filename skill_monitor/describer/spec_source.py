"""Where a discovered skill's spec comes from. The config lists the sources in order; the
first one that knows the skill answers for it. A hand-written spec that is refused is
reported, never quietly replaced by a generated one.

    files        written by hand: formulas_<skill>.json in the config volume or the package
    generated    written by a model from the skill's own description, then kept on disk
    guided       the same for a small local model: it picks the faults, code writes the spec
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import re
from abc import ABC, abstractmethod
from pathlib import Path

import skill_monitor
from skill_monitor.core import spec_gate
from skill_monitor.core.registry import Registry
from skill_monitor.core.skill_director import SpecRequest, SpecResult
from skill_monitor.describer import generate_formulas, guided_spec
from skill_monitor.describer.llm_client import LLM_CLIENTS, LlmClient, LlmUnavailable

SPEC_SOURCES = Registry("skills.specs")

GUIDANCE = """
ADDITIONAL RULES FOR THIS SKILL:
A. The monitor evaluates everything {tick_hz} time(s) per second, from the moment the skill
   starts until just after it ends.
B. The skill_* fields describe the current run and exist for every skill. Success is
   `skill_ended and skill_success`; failure is `skill_ended and not skill_success`. Build
   terminal_success and terminal_failure on them, plus sensor evidence where a sensor really
   measures the outcome.
C. Rules are Python: True / False / None, ==, and, or, not. No function calls. Only the rule
   of an atomic proposition may name a field. Phases, formulas and terminal conditions name
   atomic propositions only: declare `running`: "True when skill_running. ..." and use `running`.
D. A failure mode or invariant must hold for a healthy robot during the WHOLE run, its start
   and its successful end included. G(p) means p is always true: write G(upright) or
   G(!collision), never G(!upright). On the tick a skill ends skill_running is already False,
   so it cannot be an invariant. Use "" where no invariant is needed.
E. Compare a string field only with a value listed as seen. Never guess a phase name.
F. A field that may be null: inside G(...) a rule over a null field counts as false. Write
   `field is None or field < 5`, or phrase it as G(!bad) with `bad` = "True when field > 5".
   Never compare a field with a duration or time limit you made up; skill_hung covers a hang.
G. Use only fields that truly bear on this skill. Never use a field as a stand-in for
   something this robot does not measure.
H. fault_category is one of SAFETY, INVARIANT, TIMEOUT, PROGRESS.
"""


class SpecSource(ABC):
    @abstractmethod
    def find(self, request: SpecRequest) -> SpecResult | None:
        """This source's answer, or None when it has nothing to say about the skill."""


@SPEC_SOURCES.register("files")
class FileSpecs(SpecSource):
    INJECTED = ("compile_formula",)

    def __init__(self, compile_formula=None):
        self._compile = compile_formula

    def find(self, request):
        try:
            path = skill_monitor.spec_path(f"formulas_{request.skill.name}.json")
            spec = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            return SpecResult(problems=(f"spec file: {exc}",), origin="file")
        return SpecResult(spec, tuple(spec_gate.problems(spec, request.schema, self._compile, by_hand=True)),
                          origin=f"file:{path.name}")


@SPEC_SOURCES.register("generated")
class GeneratedSpecs(SpecSource):
    INJECTED = ("compile_formula", "client")

    def __init__(self, cache_dir: str, llm: dict, attempts: int = 3, compile_formula=None,
                 client: LlmClient | None = None):
        self._client = client or LLM_CLIENTS.create(llm)
        self._dir, self._attempts, self._compile = Path(cache_dir), attempts, compile_formula

    @staticmethod
    def config_problems(cfg) -> list[str]:
        out = LLM_CLIENTS.problems(cfg["llm"])
        n = cfg.get("attempts", 3)
        if isinstance(n, bool) or not isinstance(n, int) or n < 1:
            out.append(f"attempts: {n!r} is not a whole number >= 1")
        return out

    def _path(self, request) -> Path:
        # The prompt is part of the identity, so a better prompt is not masked by old answers.
        about = [request.key, self._client.model, *self._asks()]
        digest = hashlib.sha256(json.dumps(about).encode()).hexdigest()[:16]
        name = "".join(c if c.isalnum() or c in "_-" else "_" for c in request.skill.name)
        return self._dir / f"{name}.{digest}.json"

    def _asks(self) -> list[str]:
        """The prompt's fixed text."""
        return [GUIDANCE, generate_formulas.formulas_prompt("", {})]

    def _write(self, request, ask, check) -> tuple[dict, list[str]]:
        """(spec, problems). `ask(prompt, schema=None)` -> the model's JSON object."""
        return generate_formulas.generate(
            request.skill.brief(), request.schema, llm=lambda _url, _model, prompt: ask(prompt),
            attempts=self._attempts, check=lambda s: check(self._tidy(s)),
            guidance=GUIDANCE.format(tick_hz=request.tick_hz))

    def find(self, request):
        check = lambda spec: spec_gate.problems(spec, request.schema, self._compile)  # noqa: E731
        path, origin = self._path(request), f"generated:{self._client.model}"
        try:
            spec = json.loads(path.read_text(encoding="utf-8"))
            if not check(spec):               # the file is only as trusted as a fresh answer
                return SpecResult(spec, origin=origin)
        except (OSError, ValueError):
            pass
        unavailable = []

        def ask(prompt, schema=None):
            try:
                return self._client.complete_json(prompt, schema)
            except LlmUnavailable as exc:
                unavailable.append(str(exc))
                raise

        try:
            spec, problems = self._write(request, ask, check)
        except Exception as exc:                  # no connection, or an answer of the wrong shape
            spec, problems = {}, [f"{type(exc).__name__}: {exc}"]
        if unavailable or problems:
            return SpecResult(problems=tuple(problems), origin=origin, retry=bool(unavailable))
        self._store(path, spec)
        return SpecResult(spec, origin=origin)

    @staticmethod
    def _tidy(spec):
        """Drop guessed times (nothing tells the model how long the skill takes, and its guess
        would fault a long healthy run; skill_hung covers a hang) and write
        JSON's true/false as Python's."""
        phases = spec.get("execution_phases") or []
        for phase in phases:
            phase.pop("timing_bounds", None)
        for part in [*phases, spec.get("terminal_success") or {}, spec.get("terminal_failure") or {}]:
            for key in part.keys() & {"condition", *spec_gate.GUARDS}:
                if isinstance(part[key], (str, bool)):
                    part[key] = re.sub(r"\b(true|false)\b", lambda m: m[0].title(), str(part[key]))
        return spec

    def _store(self, path: Path, spec: dict) -> None:
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(spec, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except OSError as exc:                # a spec that cannot be kept is still a spec
            print(f"[specs] could not keep {path}: {exc}")


@SPEC_SOURCES.register("guided")
class GuidedSpecs(GeneratedSpecs):
    def _asks(self):
        return [inspect.getsource(guided_spec)]   # the prompt and the shape built around the answer

    def _write(self, request, ask, check):
        return guided_spec.write(request.skill.name, request.skill.brief(), request.schema,
                                 ask, check, self._attempts)


class SpecChain:
    def __init__(self, sources):
        self._sources = list(sources)

    def find(self, request: SpecRequest) -> SpecResult:
        """Never raises: this runs on a worker thread, where an exception is lost. Only a source
        that could not be reached passes the question on."""
        unreachable = []
        for source in self._sources:
            try:
                result = source.find(request)
            except Exception as exc:
                result = SpecResult(problems=(f"{type(source).__name__}: {type(exc).__name__}: {exc}",))
            if result is not None and not result.retry:
                return result
            unreachable += result.problems if result else ()
        return SpecResult(problems=tuple(unreachable) or ("no spec source knows this skill",),
                          retry=bool(unreachable))

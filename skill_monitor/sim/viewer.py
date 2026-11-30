"""Episode viewer: the monitor's run over each recorded episode, tick by tick --
verdict, phase, automata, raw topics and the spec they were judged against.

    python3 -m skill_monitor.sim.viewer <dataset_dir> --results results.csv --traces traces/
    # then open http://127.0.0.1:8092

Reads what `episodes eval --out --traces` wrote, so it needs neither spot nor ROS.
Serves only the page, the results, the traces and JPEGs under <dataset_dir>; binds to
loopback. Read-only: nothing on the page changes anything.

ponytail: an offline page next to the live console (frontend/web.py), not inside it.
The console is a live stream with no episode list and no scrubbing; feed it from an
episode bus if the two ever need to be one surface.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from skill_monitor.core import llm_prompt
from skill_monitor.sim.episodes import metrics, trace_name

PAGE = Path(__file__).resolve().parent / "viewer.html"


def inside(root: Path, rel: str) -> Path | None:
    """`root/rel` if it resolves to an existing file under root, else None."""
    p = (root / rel).resolve()
    return p if p.is_file() and p.is_relative_to(root.resolve()) else None


def required_aps(spec: dict) -> set:
    """The APs the live monitor asks the evaluator for: those its formulas, phases and
    terminal conditions read (monitor_node.required_aps). Only these are ever sent."""
    import re
    text = " ".join(
        [f["formula"] for f in spec.get("ltl_formulas", []) + spec.get("named_failure_modes", [])]
        + [str(v) for p in spec.get("execution_phases", []) for k, v in p.items()
           if k.endswith("condition") or k in ("invariant", "precondition")]
        + [spec.get(k, {}).get("condition", "") for k in ("terminal_success", "terminal_failure")])
    return set(re.findall(r"[A-Za-z_]\w*", text)) & set(spec["atomic_propositions"])


def prompts(spec: dict, trace: dict, i: int) -> dict:
    """What would go to a language model at tick `i`, built by core/llm_prompt."""
    tk = trace["ticks"][i]
    phase = (tk.get("phase") or {}).get("name") or "Idle"
    needed = required_aps(spec)
    text_aps = [ap for ap in llm_prompt.rule_less_aps(spec)
                if ap in needed and ap not in spec.get("vision_aps", [])]
    frame = next((f for t, f in reversed(trace["frames"]) if t <= tk["t"]),
                 trace["frames"][0][1] if trace["frames"] else None)
    vision_aps = spec.get("vision_aps", [])
    return {
        "tick": tk["t"], "phase": phase, "required_aps": sorted(needed),
        "text": {"aps": text_aps, "prompt": llm_prompt.text_prompt(
            skill=spec.get("skill_name", ""), description=spec.get("description", ""),
            phase=phase, sensor_eval=tk["sensor"], llm_aps=text_aps,
            ap_descriptions=spec["atomic_propositions"],
            terminal_success=spec.get("terminal_success"),
            terminal_failure=spec.get("terminal_failure")) if text_aps else None},
        "vision": {"aps": vision_aps, "used_by_formulas": sorted(set(vision_aps) & needed),
                   "frame": frame,
                   "request": llm_prompt.vision_request(
                       spec, phase, f"data:image/jpeg;base64,<{Path(frame).name if frame else 'no frame'}"
                       f", R/B corrected, base64>", "<model: TODO(ask)>") if vision_aps else None},
    }


def spec_prompt(adapter: dict, response: Path | None = None) -> dict:
    """The prompt that GENERATES a spec (its APs, formulas, phases) from the skill
    description and the adapter's keys: describer/generate_formulas.formulas_prompt,
    exactly as `skill-monitor-generate` sends it."""
    from skill_monitor.describer import generate_formulas
    from skill_monitor.sim.episodes import DESCRIPTION
    desc = DESCRIPTION.read_text(encoding="utf-8")
    schema = adapter.get("schema", {})
    return {"description_file": str(DESCRIPTION.relative_to(DESCRIPTION.parents[3])),
            "schema_keys": sorted(schema),
            "prompt": generate_formulas.formulas_prompt(desc, schema),
            "repair": generate_formulas.REPAIR_PROMPT,
            "response": json.loads(response.read_text(encoding="utf-8")) if response else None}


def make_handler(data: Path, results: Path, traces: Path):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, body: bytes, ctype: str, code: int = 200):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj):
            self._send(json.dumps(obj).encode(), "application/json")

        def do_GET(self):  # noqa: N802 - http.server API
            u = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if u.path == "/":
                return self._send(PAGE.read_bytes(), "text/html; charset=utf-8")
            if u.path == "/api/episodes":
                with open(results, encoding="utf-8") as f:
                    return self._json(list(csv.DictReader(f)))
            if u.path == "/api/metrics":
                with open(results, encoding="utf-8") as f:
                    return self._json(metrics(list(csv.DictReader(f))))
            if u.path == "/api/monitor":
                p = inside(traces, "monitor.json")
                return self._send(p.read_bytes(), "application/json") if p \
                    else self._send(b"{}", "application/json")
            if u.path == "/api/prompt":
                p, ctx = inside(traces, trace_name(q.get("ep", ""))), inside(traces, "monitor.json")
                if not (p and ctx):
                    return self._send(b"no trace for that episode", "text/plain", 404)
                trace = json.loads(p.read_text(encoding="utf-8"))
                spec = json.loads(ctx.read_text(encoding="utf-8"))["spec"]
                i = max(0, min(len(trace["ticks"]) - 1, int(q.get("i", "0"))))
                return self._json(prompts(spec, trace, i))
            if u.path == "/api/spec_prompt":
                ctx = inside(traces, "monitor.json")
                adapter = json.loads(ctx.read_text(encoding="utf-8")).get("adapter", {}) if ctx else {}
                return self._json(spec_prompt(adapter, inside(traces, "spec_generation.json")))
            if u.path == "/api/trace":
                p = inside(traces, trace_name(q.get("ep", "")))
                return self._send(p.read_bytes(), "application/json") if p \
                    else self._send(b"no trace for that episode", "text/plain", 404)
            if u.path == "/frame":
                p = inside(data, q.get("f", ""))
                if p and p.suffix.lower() in (".jpg", ".jpeg"):
                    return self._send(p.read_bytes(), "image/jpeg")
            self._send(b"not found", "text/plain", 404)

        def log_message(self, *a):  # quiet
            pass

    return Handler


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("data", type=Path, help="dataset dir that was evaluated")
    ap.add_argument("--results", type=Path, required=True, help="CSV from `episodes eval --out`")
    ap.add_argument("--traces", type=Path, required=True, help="dir from `episodes eval --traces`")
    ap.add_argument("--host", default="127.0.0.1", help="loopback by default; no authentication")
    ap.add_argument("--port", type=int, default=8092)
    a = ap.parse_args(argv)
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(a.data, a.results, a.traces))
    print(f"episode viewer on http://{a.host}:{srv.server_port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

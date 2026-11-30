"""paper/data/*.csv -> paper/tables/*.tex. Tables are generated, never typed in.

    python3 paper/experiments/make_tables.py
The CSV comes from `python3 -m skill_monitor.sim.episodes eval ... --out` (needs spot).
"""

import csv
import json
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
DATA = HERE / "data" / "g1_grasp_failed_129.csv"
OUT = HERE / "tables"
SPEC = HERE.parent / "skill_monitor" / "specs" / "formulas_g1_bottle_grab.json"
TRUE_WHEN = re.compile(r"True when (.+?)\.(?:\s|$)")  # mirrors spec_contract.rule_of
HORIZON_S = 25.0
#: Strict agreement: the monitor's cause names the labelled event itself, not a
#: symptom of it (a stopped controller silences the camera too, so camera_silent
#: is a symptom; a fallen bottle that was first seen dropped or pushed is not "fallen").
STRICT = {
    "bottle_fallen": {"bottle_knocked_over", "bottle_fell"},
    "controller_stopped": {"stack_silent", "policy_stale"},
    "tracking_blocked": {"stack_silent", "policy_stale"},
    "recorder_closed": {"stack_silent", "camera_silent"},
    "time_limit": {"not_held_at_end"},
}


def tex(s):
    return str(s).replace("_", r"\_")


def modes_table():
    """The spec's failure modes, each G(psi) with every AP replaced by its rule."""
    spec = json.loads(SPEC.read_text(encoding="utf-8"))
    rules = {ap: TRUE_WHEN.search(d).group(1).strip().rstrip(".")
             for ap, d in spec["atomic_propositions"].items()}

    def expand(formula):
        inner = re.fullmatch(r"G\((.*)\)", formula).group(1)  # this spec is all G(psi)
        return re.sub(r"\b\w+\b", lambda m: f"({rules[m.group(0)]})"
                      if m.group(0) in rules else m.group(0), inner)

    lines = [r"\begin{tabular}{@{}lp{0.52\columnwidth}l@{}}", r"\toprule",
             r"Failure mode & $\psi$ (must hold at every tick) & Category \\", r"\midrule"]
    for m in spec["named_failure_modes"]:
        psi = expand(m["formula"]).replace("&&", "and").replace("!", "not ")
        lines.append(f"\\texttt{{{tex(m['name'])}}} & \\raggedright\\texttt{{{tex(psi)}}} & "
                     f"{m['fault_category'].capitalize()} \\\\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (OUT / "e2_modes.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    rows = list(csv.DictReader(open(DATA, encoding="utf-8")))
    by_reason = defaultdict(Counter)
    for r in rows:
        by_reason[r["label_reason"]][r["cause"] or "SUCCESS"] += 1
    lines = [r"\begin{tabular}{@{}llr@{}}", r"\toprule",
             r"Dataset label & Monitor cause & $n$ \\", r"\midrule"]
    for reason in sorted(by_reason, key=lambda k: -sum(by_reason[k].values())):
        causes = by_reason[reason].most_common()
        for i, (cause, n) in enumerate(causes):
            first = (f"\\texttt{{{tex(reason)}}} ({sum(by_reason[reason].values())})"
                     if i == 0 else "")
            lines.append(f"{first} & \\texttt{{{tex(cause)}}} & {n} \\\\")
        lines.append(r"\addlinespace")
    lines[-1] = r"\bottomrule"
    lines.append(r"\end{tabular}")
    (OUT / "e2_confusion.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")

    modes_table()
    caught = sum(r["verdict"] == "FAILURE" for r in rows)
    strict = sum(r["cause"] in STRICT.get(r["label_reason"], ()) for r in rows)
    # A stopped controller first reported as camera_silent: the camera went stale first
    # (ties go to stack_silent, which the monitor steps first).
    stopped = [r for r in rows if r["label_reason"] == "controller_stopped"]
    cam_first = sum(r["cause"] == "camera_silent" for r in stopped)
    # Trivial baseline: the harness ended the episode before the 25 s horizon. The 0.1 s
    # tolerance keeps a full-length episode missing its final 10 Hz record "full".
    early = sum(float(r["label_seconds"]) < HORIZON_S - 0.1 for r in rows)
    agree = sum(r["agrees"] == "True" for r in rows)
    rej = [r for r in rows if r["manual_reject"]]
    rej_success = sum(r["verdict"] == "SUCCESS" for r in rej)
    lead = {}
    for reason in ("bottle_fallen", "controller_stopped", "time_limit"):
        d = [float(r["label_seconds"]) - float(r["t_detect"]) for r in rows
             if r["label_reason"] == reason and r["t_detect"] not in ("", "None")]
        lead[reason] = (statistics.median(d), min(d), max(d), len(d))
    macros = [
        f"\\newcommand{{\\nEpisodes}}{{{len(rows)}}}",
        f"\\newcommand{{\\nCaught}}{{{caught}}}",
        f"\\newcommand{{\\nMissed}}{{{len(rows) - caught}}}",
        f"\\newcommand{{\\nAgree}}{{{agree}}}",
        f"\\newcommand{{\\nRejects}}{{{len(rej)}}}",
        f"\\newcommand{{\\nRejectsPassed}}{{{rej_success}}}",
        f"\\newcommand{{\\nStrict}}{{{strict}}}",
        f"\\newcommand{{\\nEarly}}{{{early}}}",
        f"\\newcommand{{\\leadStoppedCamera}}{{{cam_first}}}",
        f"\\newcommand{{\\nStopped}}{{{len(stopped)}}}",
        f"\\newcommand{{\\leadFallenMin}}{{{lead['bottle_fallen'][1]:.1f}}}",
        f"\\newcommand{{\\leadFallenMax}}{{{lead['bottle_fallen'][2]:.1f}}}",
        f"\\newcommand{{\\lagStoppedMin}}{{{-lead['controller_stopped'][2]:.1f}}}",
        f"\\newcommand{{\\lagStoppedMax}}{{{-lead['controller_stopped'][1]:.1f}}}",
        f"\\newcommand{{\\leadFallenMedian}}{{{lead['bottle_fallen'][0]:.1f}}}",
        f"\\newcommand{{\\leadStoppedMedian}}{{{-lead['controller_stopped'][0]:.1f}}}",
    ]
    (OUT / "e2_numbers.tex").write_text("\n".join(macros) + "\n", encoding="utf-8")
    print("\n".join(macros))


if __name__ == "__main__":
    main()

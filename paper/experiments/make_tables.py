"""paper/data/*.csv -> paper/tables/*.tex. Tables are generated, never typed in.

    python3 paper/experiments/make_tables.py
The CSV comes from `python3 -m skill_monitor.sim.episodes eval ... --out` (needs spot).
"""

import csv
import statistics
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
DATA = HERE / "data" / "g1_grasp_failed_129.csv"
OUT = HERE / "tables"


def tex(s):
    return str(s).replace("_", r"\_")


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

    caught = sum(r["verdict"] == "FAILURE" for r in rows)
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
        f"\\newcommand{{\\leadFallenMedian}}{{{lead['bottle_fallen'][0]:.1f}}}",
        f"\\newcommand{{\\leadStoppedMedian}}{{{-lead['controller_stopped'][0]:.1f}}}",
    ]
    (OUT / "e2_numbers.tex").write_text("\n".join(macros) + "\n", encoding="utf-8")
    print("\n".join(macros))


if __name__ == "__main__":
    main()

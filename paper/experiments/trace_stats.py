"""Per-episode facts from `episodes eval --traces` -> paper/data/*_ticks.csv.

    python3 paper/experiments/trace_stats.py <traces_dir>

The traces are large and stay out of the repo; this CSV is what make_tables reads.
"""

import csv
import json
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "data" / "g1_grasp_failed_129_ticks.csv"
GRASP_LOST = "phase:Hold:progress"


def facts(d):
    ticks, res = d["ticks"], d["result"]
    end = float(d["label"]["seconds"])
    rec = [x for x in ticks if x["t"] <= end + 1e-9]  # ticks while the recording ran
    lost_at = (res.get("faults") or {}).get(GRASP_LOST)
    regrasp = (lost_at is not None and
               any(x["aps"].get("grasped") for x in rec if x["t"] > lost_at))
    return {
        "episode": d["episode"],
        "grasped_at_horizon": bool(ticks[-1]["aps"].get("grasped")),
        "phase_at_end": rec[-1]["phase"]["name"] if rec else "",
        "grasped_at_end": bool(rec[-1]["aps"].get("grasped")) if rec else False,
        "regrasped_after_loss": regrasp,
    }


def main(traces):
    rows = [facts(json.load(open(p, encoding="utf-8")))
            for p in sorted(Path(traces).glob("*.json")) if p.name != "monitor.json"]
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} episodes -> {OUT}")


if __name__ == "__main__":
    main(sys.argv[1])

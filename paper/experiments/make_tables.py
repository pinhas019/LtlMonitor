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
DATA = HERE / "data" / "g1_grasp_failed_129.csv"            # hand-written spec, raw topics
SONNET = HERE / "data" / "g1_grasp_failed_129_sonnet.csv"   # Sonnet-generated spec
TICKS = HERE / "data" / "g1_grasp_failed_129_ticks.csv"     # experiments/trace_stats.py
#: The superseded run whose rules read the bottle's simulator pose (commit 06c9138). Used
#: ONLY as a timing label for when the bottle fell, like the harness labels; never as input.
SIMREF = HERE / "data" / "g1_grasp_failed_129_simstate_reference.csv"
SIM_FALL = {"bottle_knocked_over", "bottle_fell", "bottle_pushed_away", "dropped_in_air"}
OUT = HERE / "tables"
SPEC = HERE.parent / "skill_monitor" / "specs" / "formulas_g1_bottle_grab.json"
TRUE_WHEN = re.compile(r"True when (.+?)\.(?:\s|$)")  # mirrors spec_contract.rule_of
HORIZON_S = 25.0
#: Strict agreement: the monitor's cause names the labelled event itself, not a
#: symptom of it. Raw topics only: no rule sees the bottle, so nothing names a fall
#: (a lost grasp is its symptom); a stopped stack is named by its proprioceptive
#: streams going quiet, not by the camera's; a time limit is named by "never grasped"
#: or "not held at the end", not by a grasp lost earlier.
STRICT = {
    "bottle_fallen": set(),
    "controller_stopped": {"sensors_silent"},
    "tracking_blocked": {"sensors_silent"},
    "recorder_closed": {"sensors_silent", "camera_silent"},
    "time_limit": {"not_held_at_end", "phase:Reach:timeout"},
}
#: Causes that say only "a stream went quiet".
SILENT = {"sensors_silent", "camera_silent"}
GRASP_LOST = "phase:Hold:progress"


def signed(x):
    """A signed number with a real minus sign in text mode."""
    return f"{x:+.1f}".replace("-", "$-$").replace("+", "$+$")


def tex(s):
    return str(s).replace("_", r"\_")


def modes_table():
    """The spec's failure modes, each G(psi) with every AP replaced by its rule."""
    spec = json.loads(SPEC.read_text(encoding="utf-8"))
    rules = {ap: m.group(1).strip().rstrip(".")   # camera APs have no rule: not evaluated
             for ap, d in spec["atomic_propositions"].items() if (m := TRUE_WHEN.search(d))}

    def expand(formula):
        inner = re.fullmatch(r"G\((.*)\)", formula).group(1)  # this spec is all G(psi)
        return re.sub(r"\b\w+\b", lambda m: f"({rules[m.group(0)]})"
                      if m.group(0) in rules else m.group(0), inner)

    lines = [r"\begin{tabular}{@{}lp{0.44\columnwidth}l@{}}", r"\toprule",
             r"Failure mode & $\psi$ (must hold at every tick) & Category \\", r"\midrule"]
    for m in spec["named_failure_modes"]:
        psi = expand(m["formula"]).replace("&&", "and").replace("!", "not ")
        lines.append(f"\\texttt{{{tex(m['name'])}}} & \\raggedright\\texttt{{{tex(psi)}}} & "
                     f"{m['fault_category'].capitalize()} \\\\")
    # Phase faults: the machine's invariant, timeout and progress checks (Sec. formal).
    lines += [r"\midrule", r"Phase fault & Fires when & Category \\", r"\midrule"]
    for p in spec["execution_phases"]:
        name, steps = p["phase"], p["timing_bounds"]["max_steps"]
        rows = [("invariant", f"not ({rules.get(p['invariant'], p['invariant'])}) at a tick",
                 p["invariant_fault_category"]),
                ("timeout", f"{steps} ticks in the phase", "TIMEOUT")]
        if p["progress_condition"] != "True":
            pc = rules.get(p["progress_condition"], p["progress_condition"])
            rows.append(("progress", f"not ({pc}) for {p.get('progress_violation_limit', 3)} consecutive ticks", "PROGRESS"))
        for kind, when, cat in rows:
            lines.append(f"\\texttt{{phase:{name}:{kind}}} & \\raggedright\\texttt{{{tex(when)}}} & "
                         f"{cat.capitalize()} \\\\")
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
    # (ties go to sensors_silent, which the monitor steps first).
    stopped = [r for r in rows if r["label_reason"] == "controller_stopped"]
    cam_first = sum(r["cause"] == "camera_silent" for r in stopped)
    # Trivial baseline: the harness ended the episode early. Durations split cleanly:
    # every non-time-limit episode ends by `short_max`, every time-limit one runs at
    # least `full_min`, so any cut between the two gives the same count.
    secs = [(float(r["label_seconds"]), r["label_reason"]) for r in rows]
    short_max = max(s for s, why in secs if why != "time_limit")
    full_min = min(s for s, why in secs if why == "time_limit")
    assert short_max < full_min, "no clean duration gap: pick the baseline cut by hand"
    early = sum(s < full_min for s, _ in secs)
    silent = sum(r["cause"] in SILENT for r in rows)
    strict_prose = "; ".join(
        f"\\texttt{{{tex(k)}}} $\\mapsto$ " + (" or ".join(f"\\texttt{{{tex(c)}}}" for c in sorted(v)) or "nothing")
        for k, v in STRICT.items())
    (OUT / "e2_strict.tex").write_text(strict_prose + "\n", encoding="utf-8")
    agree = sum(r["agrees"] == "True" for r in rows)
    rej = [r for r in rows if r["manual_reject"]]
    rej_success = sum(r["verdict"] == "SUCCESS" for r in rej)
    # Exact agreements that are only a tie-break between two silent sources.
    ties = sum(r["cause"] == "sensors_silent" and r["cause"] in STRICT.get(r["label_reason"], ())
               and json.loads(r["faults"]).get("camera_silent") == float(r["t_detect"])
               for r in rows)
    # The other exact agreements: Reach's 250-tick bound is the 25 s horizon itself.
    reach = [r for r in rows if r["cause"] == "phase:Reach:timeout"
             and r["cause"] in STRICT.get(r["label_reason"], ())]
    assert all(float(r["t_detect"]) == HORIZON_S for r in reach), "a Reach timeout before 25 s"
    strict_reach = len(reach)
    assert ties + strict_reach == strict, "exact agreements other than ties and Reach: say so"
    # Silence is seen after the recording ends: lag over every silent cause.
    lag = [float(r["t_detect"]) - float(r["label_seconds"]) for r in rows if r["cause"] in SILENT]
    ticks = {r["episode"]: r for r in csv.DictReader(open(TICKS, encoding="utf-8"))}
    assert set(ticks) == {r["episode"] for r in rows}
    # Second trivial rule: ended early, or the hand presses on nothing at 25 s.
    in_base2 = [r for r in rows if float(r["label_seconds"]) < full_min or
                ticks[r["episode"]]["grasped_at_horizon"] == "False"]
    base2 = len(in_base2)
    assert all(r["verdict"] == "FAILURE" for r in in_base2), "ablation flags one the monitor misses"
    # What the lenient count is made of, and every grasp-loss fault that came back.
    len_by = Counter(r["cause"] for r in rows if r["agrees"] == "True")
    assert sum(len_by.values()) == len_by[GRASP_LOST] + sum(len_by[c] for c in SILENT) \
        + len_by["phase:Reach:timeout"], "a lenient cause outside the three groups: say so"
    gl = [r for r in rows if r["cause"] == GRASP_LOST]
    slips = [r for r in gl if ticks[r["episode"]]["regrasped_after_loss"] == "True"]
    # The physically successful episodes (human rejects): any fault at all is a false alarm.
    rej_faults = sum(r["faults"] not in ("", "{}") for r in rows if r["manual_reject"])
    # When did the bottle fall, by the simulator's state? Grasp loss minus that time.
    ref = {r["episode"]: r for r in csv.DictReader(open(SIMREF, encoding="utf-8"))}
    assert all(ref[r["episode"]]["label_seconds"] == r["label_seconds"] for r in rows)

    def sim_fall(e):
        t_ = [v for k, v in json.loads(ref[e]["faults"]).items() if k in SIM_FALL]
        return min(t_) if t_ else None
    falls_ = [r for r in rows if r["label_reason"] == "bottle_fallen"]
    held = [r for r in falls_ if r["cause"] == GRASP_LOST
            and ticks[r["episode"]]["regrasped_after_loss"] != "True"]
    vs_fall = [float(r["t_detect"]) - sim_fall(r["episode"]) for r in held]
    slip_ahead = [sim_fall(r["episode"]) - float(r["t_detect"]) for r in falls_
                  if r["cause"] == GRASP_LOST and ticks[r["episode"]]["regrasped_after_loss"] == "True"]
    # Falls seen through the grasp going away, vs. only through the recording stopping.
    falls = [r for r in rows if r["label_reason"] == "bottle_fallen"]
    fall_grasp = [float(r["label_seconds"]) - float(r["t_detect"])
                  for r in falls if r["cause"] == GRASP_LOST]
    fall_silent = sum(r["cause"] in SILENT for r in falls)
    assert len(fall_grasp) + fall_silent == len(falls), "a fall with another cause: say so"
    # Grasp lost, then back: the fault fired on an earlier slip, not on the fall.
    regrasp = [float(r["label_seconds"]) - float(r["t_detect"]) for r in falls
               if r["cause"] == GRASP_LOST and ticks[r["episode"]]["regrasped_after_loss"] == "True"]
    assert all(x > 2.0 for x in regrasp), "a regrasp within 2 s of the fall: reword the text"
    fall_lost = [x for r, x in zip([r for r in falls if r["cause"] == GRASP_LOST], fall_grasp)
                 if ticks[r["episode"]]["regrasped_after_loss"] != "True"]
    silent_phase = [ticks[r["episode"]]["phase_at_end"] for r in falls if r["cause"] in SILENT]
    silent_held = sum(ticks[r["episode"]]["grasped_at_end"] == "True"
                      for r in falls if r["cause"] in SILENT and
                      ticks[r["episode"]]["phase_at_end"] == "Hold")
    assert silent_held == silent_phase.count("Hold"), "a silent fall in Hold without a grasp"
    tl = [r for r in rows if r["label_reason"] == "time_limit"]
    tl_flagged = sum(r["verdict"] == "FAILURE" for r in tl)
    tl_never = sum(r["cause"] in ("phase:Reach:timeout", "not_held_at_end") for r in tl)
    tl_lost = sum(r["cause"] == GRASP_LOST for r in tl)
    assert early + tl_flagged == caught, "baseline + flagged time limits != flagged: recheck"
    # The Sonnet-generated spec over the same episodes, compared episode by episode.
    son = {r["episode"]: r for r in csv.DictReader(open(SONNET, encoding="utf-8"))}
    assert set(son) == {r["episode"] for r in rows}
    son_caught = sum(r["verdict"] == "FAILURE" for r in son.values())
    son_same_verdict = sum(son[r["episode"]]["verdict"] == r["verdict"] for r in rows)
    both = [(r, son[r["episode"]]) for r in rows
            if r["verdict"] == son[r["episode"]]["verdict"] == "FAILURE"]
    dt = [float(s["t_detect"]) - float(h["t_detect"]) for h, s in both]
    son_same_t = sum(abs(d) < 1e-6 for d in dt)
    # Where the two specs differ in time: the generated spec's own Grasp phase fired first.
    earlier = [(h, s) for h, s in both if float(s["t_detect"]) < float(h["t_detect"]) - 1e-6]
    later = [(h, s) for h, s in both if float(s["t_detect"]) > float(h["t_detect"]) + 1e-6]
    son_grasp = sum(s["cause"] == "phase:Grasp:progress" for _, s in earlier)
    assert son_grasp == len(earlier), "the generated spec fired earlier for another reason"
    later_slip = [h for h, _ in later if ticks[h["episode"]]["regrasped_after_loss"] == "True"]
    later_rest = [float(s["t_detect"]) - float(h["t_detect"]) for h, s in later
                  if ticks[h["episode"]]["regrasped_after_loss"] != "True"]
    macros = [
        f"\\newcommand{{\\nEpisodes}}{{{len(rows)}}}",
        f"\\newcommand{{\\nCaught}}{{{caught}}}",
        f"\\newcommand{{\\nMissed}}{{{len(rows) - caught}}}",
        f"\\newcommand{{\\nAgree}}{{{agree}}}",
        f"\\newcommand{{\\nRejects}}{{{len(rej)}}}",
        f"\\newcommand{{\\nRejectsPassed}}{{{rej_success}}}",
        f"\\newcommand{{\\nStrict}}{{{strict}}}",
        f"\\newcommand{{\\nEarly}}{{{early}}}",
        f"\\newcommand{{\\shortMax}}{{{short_max:.1f}}}",
        f"\\newcommand{{\\fullMin}}{{{full_min:.1f}}}",
        f"\\newcommand{{\\nSilent}}{{{silent}}}",
        f"\\newcommand{{\\leadStoppedCamera}}{{{cam_first}}}",
        f"\\newcommand{{\\nStopped}}{{{len(stopped)}}}",
        f"\\newcommand{{\\nFalls}}{{{len(falls)}}}",
        f"\\newcommand{{\\nFallGrasp}}{{{len(fall_grasp)}}}",
        f"\\newcommand{{\\nFallSilent}}{{{fall_silent}}}",
        f"\\newcommand{{\\leadGraspMin}}{{{min(fall_grasp):.1f}}}",
        f"\\newcommand{{\\leadGraspMedian}}{{{statistics.median(fall_grasp):.1f}}}",
        f"\\newcommand{{\\leadGraspMax}}{{{max(fall_grasp):.1f}}}",
        f"\\newcommand{{\\nTimeLimit}}{{{len(tl)}}}",
        f"\\newcommand{{\\nTimeFlagged}}{{{tl_flagged}}}",
        f"\\newcommand{{\\nTimeNever}}{{{tl_never}}}",
        f"\\newcommand{{\\nTimeLost}}{{{tl_lost}}}",
        f"\\newcommand{{\\nSonCaught}}{{{son_caught}}}",
        f"\\newcommand{{\\nSonSameVerdict}}{{{son_same_verdict}}}",
        f"\\newcommand{{\\nSonBoth}}{{{len(both)}}}",
        f"\\newcommand{{\\nSonSameT}}{{{son_same_t}}}",
        f"\\newcommand{{\\sonDtMin}}{{{min(dt):.0f}}}",
        f"\\newcommand{{\\sonDtMax}}{{{max(dt):+.0f}}}",
        f"\\newcommand{{\\nSonEarlier}}{{{len(earlier)}}}",
        f"\\newcommand{{\\nSonLater}}{{{len(later)}}}",
        f"\\newcommand{{\\sonEarlierMax}}{{{-min(dt):.0f}}}",
        f"\\newcommand{{\\nSonLaterSlip}}{{{len(later_slip)}}}",
        f"\\newcommand{{\\sonLaterRestMax}}{{{max(later_rest):.1f}}}",
        f"\\newcommand{{\\nFallLost}}{{{len(fall_lost)}}}",
        f"\\newcommand{{\\leadLostMedian}}{{{statistics.median(fall_lost):.1f}}}",
        f"\\newcommand{{\\leadLostMin}}{{{min(fall_lost):.1f}}}",
        f"\\newcommand{{\\leadLostMax}}{{{max(fall_lost):.1f}}}",
        f"\\newcommand{{\\lagSilentMin}}{{{min(lag):.1f}}}",
        f"\\newcommand{{\\lagSilentMax}}{{{max(lag):.1f}}}",
        f"\\newcommand{{\\nStrictTies}}{{{ties}}}",
        f"\\newcommand{{\\nStrictReach}}{{{strict_reach}}}",
        f"\\newcommand{{\\nLenGrasp}}{{{len_by[GRASP_LOST]}}}",
        f"\\newcommand{{\\nLenSilent}}{{{sum(len_by[c] for c in SILENT)}}}",
        f"\\newcommand{{\\nLenReach}}{{{len_by['phase:Reach:timeout']}}}",
        f"\\newcommand{{\\nGraspFaults}}{{{len(gl)}}}",
        f"\\newcommand{{\\nSlips}}{{{len(slips)}}}",
        f"\\newcommand{{\\nRejectFaults}}{{{rej_faults}}}",
        f"\\newcommand{{\\vsFallMin}}{{{signed(min(vs_fall))}}}",
        f"\\newcommand{{\\vsFallMax}}{{{signed(max(vs_fall))}}}",
        f"\\newcommand{{\\vsFallMedian}}{{{signed(statistics.median(vs_fall))}}}",
        f"\\newcommand{{\\slipAheadMin}}{{{min(slip_ahead):.1f}}}",
        f"\\newcommand{{\\slipAheadMax}}{{{max(slip_ahead):.1f}}}",
        f"\\newcommand{{\\nBaseTwo}}{{{base2}}}",
        f"\\newcommand{{\\nBeyondBaseTwo}}{{{caught - base2}}}",
        f"\\newcommand{{\\nFallRegrasp}}{{{len(regrasp)}}}",
        f"\\newcommand{{\\nFallSilentReach}}{{{silent_phase.count('Reach')}}}",
        f"\\newcommand{{\\nFallSilentHold}}{{{silent_phase.count('Hold')}}}",
    ]
    (OUT / "e2_numbers.tex").write_text("\n".join(macros) + "\n", encoding="utf-8")
    print("\n".join(macros))


if __name__ == "__main__":
    main()

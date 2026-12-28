# RA-L draft: Monitoring Humanoid Skills from the Outside

Skill-agnostic runtime verification and failure detection over topic data. The
monitor sees a skill description, a sensor scheme and topics, and never the code.

## Build

```bash
cd paper
docker run --rm -u $(id -u):$(id -g) -v $PWD:/p -w /p texlive/texlive:latest-medium \
  latexmk -pdf -interaction=nonstopmode -halt-on-error main.tex
```

## The RA-L plan

`ral_plan.tex` is the plan from this draft to an RA-L submission (items P1..P9 that the
draft's TBDs name, RA-L rules, stop condition, decisions D1..D8). Build it like the paper:
`latexmk -pdf ral_plan.tex` in the same container.

## Numbers are generated, never typed

```bash
# 1. evaluate (needs spot: the monitor image) -> paper/data/*.csv
#    see docs/black_box_episodes.md for the docker line
python3 -m skill_monitor.sim.episodes eval <dataset_dir> --out paper/data/g1_grasp_failed_129.csv
python3 -m skill_monitor.sim.episodes eval <dataset_dir> --out paper/data/g1_grasp_failed_129_sonnet.csv \
    --spec skill_monitor/specs/generated/g1_bottle_grab_sonnet.json
# 1b. per-episode facts from the traces (eval --traces <dir>) -> paper/data/*_ticks.csv
python3 paper/experiments/trace_stats.py <traces_dir>
# 2. CSV -> tables/*.tex (the table and the \nCaught-style macros used in the text)
python3 paper/experiments/make_tables.py
```

## Before submission

- `IEEEtran.cls` is v1.7a, copied from the RSS paper: replace it with v1.8b from CTAN.
- The draft uses `ieeetr.bst` (TeX Live medium has no `IEEEtran.bst`): switch to `IEEEtran.bst`.
- Bib entries were re-verified 2026-12-08 (bib loop, round 2): every DOI entry checked against Crossref by script, the others on their venue pages. FAIL-Detect, SONIC and GR00T N1 have full author lists; DoReMi is IROS 2024; SONIC is Science Robotics 2026. FINO-Net's third author is kept as "Ak, Abdullah Cihan" although Crossref records disagree.
- E2 reports recall (`\nCaught`), two trivial baselines ("ended early", `\nEarly`, cut anywhere in the clean gap `\shortMax`..`\fullMin`; and "ended early or no grasp at 25 s", `\nBaseTwo`, from `data/*_ticks.csv`), and exact vs lenient cause agreement (`\nStrict`, of which `\nStrictTies` are silent-source tie-breaks; `\nAgree`). The `STRICT` map in `experiments/make_tables.py` defines "exact" and is rendered into the text (`tables/e2_strict.tex`); both maps were written after the labels were seen, and `STRICT` was rewritten after the raw-topic causes were seen.
- Every `\todo{}`: authors, the 93 successful episodes (false-alarm rate), E1 (nav and real G1), E3 (image channel), E4 (overhead), the ROS-services replay check, the Spot determinism check on load, the evaluator consuming ticks in the live services.
- The numbers are optimistic until a held-out split exists: the spec's author saw the labels. See `docs/black_box_episodes.md`.

## Adversarial review loop

- Pass 1 of 3 done (semantics, baseline, strict agreement, generated mode table).
- Pass 2 of 3 done (bib verified, Related Work: STL/RTAMT, execution monitoring, FAIL-Detect, SAFE, ROSMonitoring 2.0). 
- Pass 3 of 3 done (claims each hold without their TODO; offline replay and ground-truth caveats up front; baseline = clean duration gap, 102; exact/lenient agreement; terms defined; Luckcuck year = print year).
- User decisions after pass 3 (2026-11-30): keep the title and earn it by running E1; add a property with real temporal structure and rerun the 129. The first example, `G(lifted -> (grasped U !lifted))`, turned out to have the same bad prefixes as `dropped_in_air` (checked with Spot), so the user chose the latch `G(held_high -> G lifted)` instead; fix the engine so a stopped stack is one cause (first silent source as detail) instead of racing `camera_silent` vs `stack_silent`, then rerun; stop text passes and switch to experiments. Blocker: raw streams for the 93 successful episodes are not on this PC (only `Frames/rl_results_failed_20261111`).
- Raw-topics rule (2026-11-30): the monitor may use only camera, encoders, IMU, odometry and contacts, never sim ground truth or stack outputs. Since round 2 the paper reports the raw-topics spec (no bottle, no stack outputs); the old ground-truth numbers are gone from it. The latch and the stack-cause fix wait for the camera-based raw-topic adapter (the user's call), then rerun on raw topics.

## Adversarial review loop, round 2 (2026-12-08)

- Pass 1: the paper now reports the raw-topics run (regenerated with the monitor image; it reproduces `docs/black_box_episodes.md`: 121/129, lenient 103, falls 36/15/2) instead of the superseded ground-truth run. Exact map rewritten for raw-topic causes (28/129; nothing can name a fall). Gain over the ended-early baseline is stated as exactly the 19 flagged `time_limit` episodes; 17 falls are flagged only because the recording stops. Formal model: windows defined by stamps, determinism scoped to stamp-ordered replay; sink claim restricted to G(psi); why Büchi + terminal predicate rather than LTLf; the phase machine defined, since phase faults now decide most verdicts. The Sonnet-generated spec is one caveated paragraph in E2 (121/129, same verdicts, 83/121 at the same tick), not a contribution: **the user's call whether it stays**.
- Pass 2: second trivial baseline (ended early or no grasp at 25 s) flags 120 of the monitor's 121, so the abstract and conclusion now claim cause and time, not detection; the generated-spec sentence left the abstract. 3 of the 36 grasp-lost falls regrasped >2 s before the fall (an in-episode early alarm); 13 of the 17 silence-only falls ended in Reach. 14 of the 28 exact agreements are silent-source tie-breaks, disclosed at the number. Five topics share one record's stamps (per-topic silence untested). Phase machine has memory (Hold:progress); "progress property" renamed "goal formula". New script `experiments/trace_stats.py`.
- Pass 3: intro and contributions narrowed to what Related Work now claims (Ogma binds variables to topics); the 36 grasp-lost falls split into 33 held losses (0.6-1.9 s before the end) and 3 early slips, used at every number; the second baseline is called an ablation (recording end + the spec's own tau+) and the script asserts its 120 are a subset of the 121; harness success test (named groups, final second) vs the spec's counted groups at the last tick; silence lag under 1 s explained again; generated spec: 18 earlier (all its Grasp phase), 20 later (2 slips the hand spec flagged, rest <= 2.1 s); contact and odometry are simulated sensors. Build: 7 pages, no overfull boxes.
- Bib pass 1 (164c4b4): Ogma/Copilot cited and the novelty claim narrowed to derived keys + load-time contract + staleness as an AP; added LTLf, NL-to-LTL translators, safety chip, AHA, LSTM-VAE, FINO-Net; learned-policy detector claims matched to their abstracts; author lists and venues filled.
- Bib pass 2 (868bda3): every DOI checked by script against Crossref; FAIL-Detect and SAFE DOIs; FINO-Net trained on labelled failures; STL concedes timed logics express phase bounds.
- Bib pass 3 (03b1b0d): STL equivalence conditional on the adapter's folded observations; safety chip separated from planner-serving monitors; Lang2LTL wording per its abstract; `meyer1992dbc` dropped (uncited); Khalastchi dated 2019 (print year).

## Adversarial review loop, round 3 (2026-12-10, for the supervisor)

- `\todo{}` now renders as red **[TBD: ...]**; each TBD names the plan item (P1..P9) in `ral_plan.tex` (the RA-L plan; `RAL_PLAN.md` before 2026-12-10) that fills it.
- Pass 1: TBDs added where gaps were unmarked (late-sample policy, generated-spec repeats, held-out data, single silent sensor, real-G1 contact forces); engineering notes rewritten for a reader. Exact agreement (28) disclosed as 14 tie-breaks + 14 Reach timeouts that fire at the 25 s horizon, so it carries no diagnostic information (script asserts both). Wording: baseline + ablation; description names the contact groups; finite-trace rationale cited once in Formal Model; adapter extractors the grasp case uses. `RAL_PLAN.md` written (RA-L rules fetched 2026-12-10: 6 pages incl. references + 2 paid, double-anonymous, keywords on the list; success streams not on this PC).
- Pass 2: lenient 103 split (41 grasp losses / 48 end-of-recording silences / 14 horizon Reach timeouts); slips counted over all 42 grasp-loss faults (6); the 7 human rejects raise no fault (0/7, first false-alarm data point); abstract cut from ~296 to ~240 words; draft note on page 1 that P1-P9 refer to the plan; intervention TBD dropped (Limitations says shadow mode). Plan: recorded decisions honoured (title kept, latch and stack-cause fix deferred until the camera adapter), split with P4 decided before P1, all frozen at one commit, transfer windows close on acceptance, keyword and anonymity facts marked as summary/unfetched.
- Pass 3: time reference for the falls: the superseded simulator-state run (`data/g1_grasp_failed_129_simstate_reference.csv`, from 06c9138) is used only as a label of when the bottle fell; the 33 held grasp losses come -0.7..+0.5 s from it, the 3 fall slips 0.9-5.2 s before it. Rejects described as "passed the harness's automatic test" (held to the end, lifted 25-33 cm), counted both as misses and as the 0/7 data point. Intro contrast scoped to Ogma, the one tool checked. All TBDs except front matter carry a plan tag. Plan: D7 (own companion work under double-anonymous review), D8 (simulator record as timing label).
- Bib round 3 pass 1 (5a05a2b): contrasts fitted to the raw-topic spec, Related Work 1041 -> 934 words; Ogma's ROS 2 template checked (steps per message, no timer).
- Bib round 3 pass 2 (cbef0de): AESOP (RSS 2024), slip-detection survey (IEEE Access 2020), ROSMonitoring for ROS 2 actions (FMAS 2026), each DOI-checked.
- Bib round 3 pass 3 (9142359): claims re-read against sources; finite-trace rationale only in Formal Model; Related Work 882 words; RW TBDs tagged P2/P3/P4.

## Claim definition: OOD (operator, 2026-12-28)

- "OOD" means **heading to failure** (the policy is about to fail), not "a situation the policy never saw".
- Reference distribution: successful executions. Score from the spec over raw topics only, split-conformal threshold, so the false-alarm rate is bounded. Early warning is **not** guaranteed; lead time is measured.
- Statements and proofs: [theory.md](theory.md); check: `python3 experiments/check_theory.py`.
- Models and related work (HMM/POMDP monitoring, robot failure monitors):
  [related_work_monitoring.md](related_work_monitoring.md).
- Not yet in `main.tex`, `ral_plan.tex` or code. Open: whether this becomes the headline claim.


# Plan: from this draft to an RA-L submission

Draft: `paper/main.pdf` (branch `paper/ral-draft`). Everything in red **[TBD: … (P*n*)]** in the
draft is unfinished, and the tag names the plan item below that fills it.

## Where the draft stands (2026-12-10)

- **What it shows.** A monitor that reads only raw sensor topics flags 121 of 129 failed
  simulated G1 grasp episodes, offline. The end of the recording plus the spec's own
  end-of-episode check already flag 120, so the value it shows is the **cause and its
  time**, not detection: in 33 of 53 bottle falls it reports the grasp going away
  0.6–1.9 s before the episode ends.
- **What it does not show.** There is no false-alarm rate (every evaluated episode failed),
  no second skill or robot (the paper's actual claim), no view of the bottle (no camera
  content yet), no learned baseline, no live run, and no held-out data.
- **Verdict.** Not an RA-L paper yet. P1–P3 make it credible, and P4–P5 make it strong.

## RA-L constraints (fetched 2026-12-10 from ieee-ras.org)

- **Length.** Six pages in two-column IEEE format *including figures and references*, plus
  up to two extra pages at $175 each, for a maximum of eight. The draft is 7 pages with
  E1/E3/E4 still empty, so it must shrink or pay. [TBD: page budget, decision D2]
- **Review.** Double-anonymous: the submission must not name the authors, lab, repo or
  robot fleet. [TBD: anonymisation pass before submission]
- **Keywords.** The first two must come from the RA-L list, and all five in the draft
  are on it.
- **Abstract word limit.** Not found on the author page. [TBD: check the RA-L FAQ and the
  submission checklist]
- **Deadlines.** Submission is open all year. Presentation at a conference is by transfer
  within 270 days of acceptance: IROS 2027 accepts transfers until 2027-04-30, Humanoids
  2027 until 2027-06-30. [TBD: target submission date]
- **Template.** Use IEEEtran v1.8b and `IEEEtran.bst` (the draft has v1.7a and
  `ieeetr.bst`).

## Plan items

Each item lists the reviewer objection it removes, what it depends on, and the result that
would change the paper. Effort and dates are TBD until agreed.

### P1 — False alarms on the 93 successful episodes  *(highest value, cheapest)*
- **Objection removed:** "a monitor that always says failure scores the same".
- **Depends on:** the raw streams of the 93 successes. They are **not on this PC**: the
  labels point at `g1_isaac_option/rl_results` on the recording machine. [TBD: locate them]
- **Protocol:** these episodes are the only data the spec's author has not seen. **Freeze
  the spec first** (record the commit hash), evaluate once, and report whatever comes out.
  Any tuning afterwards needs new data (P6).
- **Changes the paper:** a false-alarm rate and precision. Each false alarm is analysed by
  cause (in this data, a slip and regrasp is the known candidate: 3 such slips occur
  inside failed episodes).

### P2 — E3: the camera sees the bottle
- **Objection removed:** "it cannot see the task object; falls are inferred from the hand or
  from the recording ending".
- **Depends on:** camera APs (`bottle_visible`, `bottle_upright`, `bottle_in_hand`,
  `bottle_lifted`, already declared in the spec) evaluated by classic vision and/or a
  vision-language model.
- **Changes the paper:** falls, pushes and lifts get named causes, so exact cause agreement
  becomes meaningful (today no cause can name a fall). It tests whether the 7 human
  rejects are flagged without new false alarms. It enables the full success condition and
  the latch property `G(held_high -> G lifted)` (P8).

### P3 — E1: same engine, another skill or robot
- **Objection removed:** "skill-agnostic and robot-agnostic is claimed but shown on one skill
  and one simulated robot".
- **Depends on:** a navigation spec plus adapters for the real G1 and MuJoCo or Isaac,
  with the engine and its image unchanged.
- **Changes the paper:** the title and contribution 1 become supported. Without P3,
  narrow the title (decision D3).

### P4 — A learned baseline on the same data
- **Objection removed:** "no comparison with FAIL-Detect / Sentinel / AHA".
- **Candidate:** a FAIL-Detect-style score over observable inputs and outputs (the closest
  to black-box).
- **Conflict with P1:** such a detector trains on successful episodes, the same 93 that P1
  keeps unseen. They must be split (train on part, evaluate on the rest plus the failures),
  or more successes recorded (P6).
- **Changes the paper:** the trade-off "a spec instead of training data" is measured
  rather than argued.

### P5 — Live run and overhead (E4)
- **Objection removed:** "offline replay only; the determinism claim is unscoped".
- **Depends on:**
  - the evaluator consuming the clock's ticks
  - a late-sample policy (P7)
  - all episodes played through the ROS services and compared with the replay
  - one run on the real G1
- **Changes the paper:** per-tick latency and CPU on the robot computer, verdicts that match
  between live and replay, and a real-robot result for the conclusion.

### P6 — New data and repeat runs
- **Objection removed:** "the spec's author saw the labels; there is no held-out split; the
  generated spec is one run of one model".
- **Work:**
  - record fresh episodes after the spec is frozen
  - repeat spec generation (several runs, ≥2 models) and report the spread
  - test a single sensor going silent (today five topics share one record's stamps)

### P7 — Engine fixes the paper currently discloses as gaps
- **Work:**
  - report a stopped stack as one cause (first silent source as detail) instead of racing
    two modes
  - reject a non-deterministic automaton at load
  - enforce the formula fragment
  - define a late-sample policy for the live evaluator
- **Changes the paper:** small, but each one removes a TBD and a caveat.

### P8 — A property with real temporal structure
- **Objection removed:** "the automata are not needed by this case study".
- **Work:**
  - express Hold's grasp-lost check as LTL and cross-check Spot against the phase machine
    on the 129 episodes
  - after P2, add the latch `G(held_high -> G lifted)`
- **Changes the paper:** shows where the automata matter, or makes the formal section
  honest about the phase machine doing the work.

### P9 — Submission mechanics
- anonymise
- cut to the page budget
- switch to the current template and bibliography style
- check the abstract limit
- fill the authors and date fields for the camera-ready version only

## Stop condition (proposed, for the supervisor to set)

If after P1 and P2 **either**:
- the false-alarm rate on the 93 successes is high and the cause is the spec's design,
  not a fixable rule [TBD: threshold], **or**
- with the camera, the monitor still cannot name falls better than the contact-loss proxy,

**then** this is not an RA-L paper. Target a workshop, or a runtime-verification venue with
a formal focus (the clocked semantics and the phase machine as a monitor), instead.

## Decisions for the supervisor

- **D1.** Keep or cut the language-model-generated spec paragraph (one run, one model, the
  same verdict on all 129)?
- **D2.** Page budget: aim for 6 pages, or pay for 7–8?
- **D3.** The title promises skill-agnostic failure detection, while the abstract says the
  value shown is cause and time. Narrow the title now, or keep it and earn it with P3?
- **D4.** Submit a workshop version of the current draft while P1–P3 run?
- **D5.** Does the real G1 hand publish contact forces comparable to the simulated ones?
  (P3 and P5 depend on it.)
- **D6.** The stop-condition thresholds above.

## Suggested order

P1 (data hunt plus spec freeze) → P7 (small, unblocks P5) → P2 → P3 → P5 → P4 → P6/P8 →
P9. [TBD: dates and effort, to agree with the supervisor]

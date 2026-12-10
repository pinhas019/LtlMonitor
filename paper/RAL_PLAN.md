# Plan: from this draft to an RA-L submission

Draft: `paper/main.pdf`, built from `paper/main.tex` on branch `paper/ral-draft` (the PDF
is build output, not committed). Everything in red **[TBD: …]** in the draft
is unfinished. Where a plan item below fills it, the tag names the item (P*n*); the
front-matter TBDs (authors, dates, editor) are filled at submission.

Numbers below are from the paper's generated tables at the commit that last changed this file
(`git log -1 -- paper/RAL_PLAN.md`), 2026-12-10.

## Where the draft stands (2026-12-10)

- **What it shows.** A monitor that reads only raw sensor topics flags 121 of 129 failed
  simulated G1 grasp episodes, offline. The end of the recording plus the spec's own
  end-of-episode check already flag 120, so the value it shows is the **cause and its
  time**, not detection: in 33 of 53 bottle falls it reports the grasp going away
  within a second of the bottle falling (−0.7 to +0.5 s against the simulator's record of
  the fall, used as a label only), and 0.6–1.9 s before the episode ends. So the contacts
  see a fall at about the time it happens, not earlier. The lenient cause agreement (103/129) is 41
  grasp losses, 48 silences at the end of the recording and 14 Reach timeouts that fire
  at the 25 s horizon. Only the 41 are causes found before the recording ended.
- **First false-alarm data point.** The 7 human rejects passed the harness's automatic test
  (grasp held to the end, bottle lifted 25–33 cm) and none raises any fault (0 of 7). The
  caveat: "glitching" may mean the simulated physics was wrong.
- **Known false-alarm risk.** 6 of the 42 grasp-loss faults are slips the hand recovered
  from. In the 3 that ended in a fall, the slip came 0.9–5.2 s before the fall.
- **What it does not show.** There is no false-alarm rate (every evaluated episode failed),
  no second skill or robot (the paper's actual claim), no view of the bottle (no camera
  content yet), no learned baseline, no live run, and no held-out data.
- **Verdict.** Not an RA-L paper yet. P1–P3 make it credible, and P4–P5 make it strong.

## RA-L constraints (fetched 2026-12-10 from ieee-ras.org)

- **Length.** Six pages in two-column IEEE format *including figures and references*, plus
  up to two extra pages at $175 each, for a maximum of eight. The draft is 7 pages with
  E1/E3/E4 still empty, so it must shrink or pay. [TBD: page budget, decision D2]
- **Review.** Double-anonymous (stated on the author page). The detailed rules page was not
  fetched; expect to anonymise authors, lab, repository links and self-citations.
  [TBD: read the rules and do the anonymisation pass (P9)]
- **Keywords.** All four in the draft are on the RA-L keyword list. The rule that the first
  two must come from that list was read from a summary of the author page, not verbatim.
  [TBD: confirm]
- **Abstract word limit.** Not found on the author page. The draft's abstract is about 240
  words. [TBD: check the RA-L FAQ and the submission checklist]
- **Deadlines.** Submission is open all year. A paper can be presented at a conference by
  transfer within 270 days of acceptance. The transfer windows (IROS 2027 until
  2027-04-30, Humanoids 2027 until 2027-06-30) close on **acceptance**, not submission, so
  to present at one of them, submit earlier by the length of review (not fetched).
  [TBD: target submission date]
- **Template.** Use IEEEtran v1.8b and `IEEEtran.bst` (the draft has v1.7a and
  `ieeetr.bst`).

## Plan items

Each item lists the reviewer objection it removes, what it depends on, and the result that
would change the paper. Effort and dates are TBD until agreed.

### P1 — False alarms on the 93 successful episodes  *(highest value, cheapest)*
- **Objection removed:** "a monitor that always says failure scores the same".
- **Depends on:** the raw streams of the 93 successes. They are **not on this PC**: the
  labels point at `g1_isaac_option/rl_results` on the recording machine. [TBD: locate them]
- **Precondition, decided before anything runs:** the split with P4. Once all 93 are
  evaluated, none is unseen.
- **Protocol:** these episodes are the only data the spec's author has not seen. **Freeze**
  the hand-written and generated specs, the adapter and the engine (record one commit
  hash), evaluate once, and report whatever comes out. Any tuning afterwards needs new
  data (P6).
- **Changes the paper:** a false-alarm rate and precision. Each false alarm is analysed by
  cause. Slips are the known candidate: 6 of the 42 grasp-loss faults in the failed
  episodes came back afterwards.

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
  keeps unseen. Split them **before P1 runs** (train on part, evaluate both methods on the
  rest plus the failures), or record more successes (P6).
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

### P7 — Engine fixes the paper currently discloses as gaps  *(the stopped-stack fix is deferred by the user until the camera adapter exists)*
- **Work:**
  - report a stopped stack as one cause (first silent source as detail) instead of racing
    two modes
  - reject a non-deterministic automaton at load
  - enforce the formula fragment
  - define a late-sample policy for the live evaluator
- **Changes the paper:** small, but each one removes a TBD and a caveat.

### P8 — A property with real temporal structure  *(the latch is deferred by the user until the camera adapter exists)*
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
- **D2.** Page budget: aim for 6 pages, or pay for 7–8? Candidates to cut first: the
  exact-agreement paragraph (it carries no diagnostic information on this data), the
  generated-spec paragraph (D1), and Related Work.
- **D3.** Already decided (2026-11-30): keep the title and earn it. P3 earns
  "skill-agnostic"; "failure detection" is earned by P1 (false alarms) and P2 (the
  bottle seen). The open question is the fallback: if P1 or P2 disappoints, narrow the
  title to cause reporting?
- **D4.** Submit a workshop version of the current draft while P1–P3 run?
- **D5.** Does the real G1 hand publish contact forces comparable to the simulated ones?
  (P3 and P5 depend on it.)
- **D6.** The stop-condition thresholds above.
- **D7.** Should the group's own prior or companion work (for example the robot stack or
  the RSS submission) be cited? Under double-anonymous review it has to be cited in the
  third person or withheld.
- **D8.** Is it acceptable to use the superseded simulator-state run *only* as a timing
  label for when the bottle fell (as the paper now does), given the rule that the monitor
  reads raw topics only?

## Proposed order (to agree with the supervisor)

1. P1: find the data, split it with P4, freeze, then evaluate.
2. P2: the camera adapter, which unblocks the parts of P7 and P8 the user deferred.
3. P7 and P8.
4. P3.
5. P5.
6. P4.
7. P6.
8. P9.

[TBD: dates and effort]

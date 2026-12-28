# Related work: predicting that a robot policy is about to fail

Written 2026-12-28. Not exhaustive: alphaXiv and web search, selected papers read
(mostly relevant pages, not cover to cover). Rows marked **not read** were seen as
search results only.

## The model

With the policy fixed, the loop policy + robot + world makes no free choices, so
it is a hidden Markov model (a POMDP whose actions are already chosen). The
hidden state must include whatever memory the policy has.

- hidden state `s` (where the object really is, whether it is held),
- observation `o` (joints, hand, camera),
- the skill rules as an automaton with state `q`, run alongside `s`,
- belief `b_t(s, q)` = probability of `(s, q)` given the observations so far,
- `V(s, q)` = probability of breaking a rule from `(s, q)`,
- **risk** `R_t = sum over (s, q) of b_t(s, q) V(s, q)`; alarm when `R_t >= gamma`.

A POMDP with real choices appears only if the monitor also decides what to do
(continue, stop, ask for help): then it is an optimal stopping problem.

This model is established (rows below). It is not a contribution by itself.

## Known or learned model

| Work | Assumes | Gives | Status |
|---|---|---|---|
| Stoller et al., "Runtime Verification with State Estimation", RV 2011 ([page](https://www3.cs.stonybrook.edu/~stoller/rv2011.html)) | HMM of the system | Temporal property checked through gaps in observations | search summary only |
| Junges, Torfah, Seshia, [Runtime Monitors for MDPs](https://arxiv.org/abs/2105.12322), CAV 2021 | Known MDP + sensor model | Risk of a trace = belief-weighted state risk; polynomial-time algorithm | read |
| Cleaveland et al., [Conservative Safety Monitors](https://arxiv.org/abs/2301.11330), NFM 2023 | Model built offline; calibrated state estimator | Proof that safety estimates are conservative, under both assumptions; water-tank simulation | read |
| van der Maas, Junges, [Learning Verified Monitors for HMMs](https://arxiv.org/abs/2504.05963) | Known HMM | Monitor automaton proved correct up to a horizon; checking is coNP-complete | read |
| Skurka et al., [Learning Robust Markov Models](https://arxiv.org/abs/2602.14987), 2026 | Known states and transitions; probabilities learned from simulator runs | Interval HMM, cautious risk, convergence; HMMs learned from few samples can underestimate risk | read |

## Model not known

| Work | Sees | Training data | Guarantee | Status |
|---|---|---|---|---|
| Esparza, Fischer, [RV for LTL in Stochastic Systems](https://arxiv.org/abs/2508.07963), 2025 | Full state | The current run only | Verdict eventually correct, confidence grows | read |
| Lindemann et al., [Conformal prediction for STL RV](https://arxiv.org/abs/2211.01539) | State signal | Recorded runs | Finite-sample coverage of predicted robustness | read |

Esparza and Fischer reject "probability that the run satisfies the rule" as a
confidence when the chain is unknown, because it needs a distribution over
chains. Here there are many independent episodes of the same closed loop (same
checkpoint and task distribution), so that probability can be estimated from
them. It does not carry over to another checkpoint.

## Failure monitors for learned robot policies

| Work | Reads | Failed runs needed | Guarantee | Status |
|---|---|---|---|---|
| [FAIL-Detect](https://arxiv.org/abs/2503.08558) | Policy inputs and outputs | No | Conformal band on successes | read |
| [FIPER](https://arxiv.org/abs/2510.09459), NeurIPS 2025 | Policy observation embeddings and action chunks | No | False alarms only | read |
| [SAFE](https://arxiv.org/abs/2506.09937), NeurIPS 2025 | VLA internal features | Yes | Conformal false-alarm bound on successes | read |

All three read policy internals or actions. Our monitor may read raw sensor
topics only; that is the difference to position on.

Not read, close to our claim, to be read before any "nobody has done this":
[Smoke Before Fire](https://arxiv.org/abs/2612.24820),
[ReAP](https://arxiv.org/abs/2610.16309),
[VLA-FAIL](https://arxiv.org/abs/2606.21386), and Babaee et al., "Prevent"
(SEFM 2018, predictive runtime verification by statistical learning).

## Evaluation trap

[EgoOddball](https://arxiv.org/abs/2611.38981), 2026 (read): when successful runs
end earlier than failed ones, a clock with no sensors can look like an early
warning. On their frozen GR00T test, adding vision to state and action raised
AUROC by only +.0035.

Our real data: median success 13 s, median failure 20 s, ended by the operator.
So the experiment compares runs cut to the same length, and runs a clock through
the same calibration (see "Equal length" in [theory.md](theory.md)).

## Not searched

Quickest change detection (alarm as a stopping decision). It needs annotated
failure onsets, which our data does not have.

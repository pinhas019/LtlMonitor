# Early warning of failure: what is proved and what is measured

Status: proposal (2026-12-28). Not in `main.tex` or code. Check: `python3 experiments/check_theory.py`.

## Setup

A run is a trace `x = (o_1 … o_T)` of raw topic data with outcome `Y ∈ {0 success, 1 failure}`.
`P0`, `P1` are the laws of successful and failed runs, `P0^t`, `P1^t` the laws of the first `t` ticks.
A score `s_k` uses only `o_1 … o_k`; `S_k = max_{i≤k} s_i`. The score (rules, scales, phases) is
fixed on data disjoint from calibration and test.

Calibration: final scores `S^1 … S^n` of successful runs, sorted `S_(1) ≤ … ≤ S_(n)`.
`m = ⌈(n+1)(1−α)⌉`, `q = S_(m)` (`q = ∞` if `m > n`). Alarm time `τ_a = min{k : S_k > q}`.

"Early warning" as a whole is **not** a theorem: no distribution-free argument gives a positive lead.

## T1. False alarms (classical: split conformal)

**Assume** the calibration runs and a new successful run are exchangeable. **Then**
`P(τ_a < ∞) ≤ α`. This is marginal over the mix of prompts; a per-task bound needs per-task calibration.

*Proof.* `S_k` is non-decreasing, so `{τ_a < ∞} = {S_T > q}`. If `m > n` the event is empty.
Otherwise `S_T > S_(m)` means `S_T` exceeds at least `m` of the `n` calibration scores, so its
rank from below among all `n+1` is at least `m+1` under any tie-breaking. By exchangeability,
with ties broken at random, that rank is uniform, giving at most `(n+1−m)/(n+1) ≤ α`. ∎

*Given one calibration set* (classical, Vovk; Bates et al. 2023 Prop. 1): for i.i.d. runs and a
continuous score, the false-alarm rate is `Beta(n+1−m, m)` distributed. The bound `α` holds on
average over calibration sets, not for each one.

In an experiment, a uniformly random split of a fixed pool gives exchangeability by design. In
deployment it is an assumption; a split by session tests it.

## T2. What the best early warning is (classical: Neyman–Pearson)

Let `π = P(Y=1)`. By Bayes, at a fixed tick `t`

    odds(Y=1 | o_1..o_t) = π/(1−π) · dP1^t/dP0^t .

So among level-`α` tests of the first `t` ticks, thresholding the failure probability is the most
powerful one. A score trained on successes only is a surrogate for this likelihood ratio: a
density score `−log p0` matches it only if `p1` is flat where it matters. One-class scoring buys
no need for failure data, not optimality.

**T2b (classical, Ville).** Under `P0` the likelihood ratio `Λ_t = dP1^t/dP0^t` is a nonnegative
supermartingale with mean at most 1, so `P0(sup_t Λ_t ≥ 1/α) ≤ α`. Alarming when the posterior
odds reach `π/((1−π)α)` therefore bounds the whole-run false-alarm rate with no calibration set.
This holds for the true `Λ_t` only; a learned surrogate has no such property, hence T1.

## T3. Limits of earliness

Here the test run is **independent** of the calibration runs (stronger than T1's
exchangeability), and a run that ends before `t` is padded with an "ended" symbol.

**T3a.** For any such monitor with `P0(τ_a < ∞) ≤ α` and any fixed `t`:
`P1(τ_a ≤ t) ≤ α + TV(P0^t, P1^t)`.

*Proof.* Given the calibration set, `A = {τ_a ≤ t}` is an event of the first `t` ticks, so
`P1^t(A) ≤ P0^t(A) + TV`. Average over calibration sets; `P(P0 run alarms) ≤ α`. ∎

This gives no number in practice: a classifier can only bound `TV` from below.

**T3b (no precursor, no early warning).** Suppose a failing run is a successful-law trace `x`
up to an onset `ν`, with `ν` drawn **independently of `x`** (a failure that strikes without
regard to what happened before). Then `P(τ_a < ν | failure) ≤ α`.

*Proof.* Before `ν` the alarm time is that of `x`, so
`P(τ_a < ν) = Σ_v P(ν=v) · P(τ_a(x) ≤ v−1) ≤ P0(τ_a < ∞) ≤ α`. ∎

So warning before onset more often than the false-alarm rate is possible **only if the chance
of failure onset depends on the observed history**: there has to be a precursor. The onset `ν`
(when the trace starts to differ) is not the failure time `τ_f` (when the failure happens).

So the information in the observed topics caps the lead. If the contacts change only when the
object falls, no score on contacts warns earlier; a camera can only enlarge `TV`.

## T4. Never later than the hand-written rules

**Assume** a causal score with `s_k > 0` exactly when the hand-written (Boolean) monitor reports
a fault at tick `k`, boundary cases included. Its first fault is then `τ_B = min{k : s_k > 0}`.

**(a)** If `q ≤ 0` then `τ_a ≤ τ_B` on **every** trace.
*Proof.* At `τ_B`, `S_k ≥ s_k > 0 ≥ q`. ∎

**(b)** If `q > 0` then at least `⌊(n+1)α⌋` calibration successes violate a hand-written rule.
*Proof.* `S_(m) > 0` puts at least `n−m+1 = ⌊(n+1)α⌋` scores above 0. ∎

So either the calibrated alarm is never later than the Boolean one, or the Boolean one already
faults on about an `α` share of the **calibration** successes. "Never later" is not "better":
with `q < 0` it may raise more false alarms than the rules do (still at most `α`).

**Building such a score.** A pointwise rule: `−r_j(o_k)/σ_j`, with margin `r_j` and scale
`σ_j > 0`. The three-tick progress check: the minimum violation over the last three ticks. A
step bound that fires on the `m_i`-th tick in a phase: `(c − m_i + ½)/m_i`, `c` being the ticks
in the phase. These phase checks decide most current verdicts. The sign condition must be
tested tick by tick against the engine's faults on recorded traces; the simulation here defines
the Boolean rule as `s_k > 0` and so cannot test it.

"Earlier than the rules" is not "before the failure".

## T5. A certificate for lead time (classical: conformal, on failures)

For failed run `i` with annotated onset, `L_i = τ_f − τ_a` (`−∞` if no alarm). If `n_f`
calibration failures and a new failure are exchangeable, and `ℓ = ⌊δ(n_f+1)⌋ ≥ 1`, then
`P(L_new ≥ L_(ℓ)) ≥ 1−δ`.

*Proof.* `L_new < L_(ℓ)` means its rank among the `n_f+1` values is at most `ℓ`, which has
probability at most `ℓ/(n_f+1) ≤ δ`. ∎

It certifies whatever lead the data show, including a negative one. It needs failure labels
with onset times, kept apart from anything used to design the score.

## Measured, not proved

- Power (share of failures alarmed) and lead time.
- `P(failure | alarm)`. The 200/200 recordings are case-control, so take true- and false-positive
  rates from them and apply Bayes at the real failure rate:
  `π·TPR / (π·TPR + (1−π)·FPR)`, with `π = 14/112` for ds5 90k on the benchmark.
- That the calibrated margin warns before the Boolean rule. T4 gives "not later" only if `q ≤ 0`.

**Refuted if**, at equal `α`, the monitor's lead and power do no better than duration alone or a
distance-to-successful-runs score without the spec.

**Equal length, so that duration cannot be the signal** (`experiments/clock_check.py`):

- Pad the alarm record, never the sensor data: after a run ends, its alarm state is held to a
  common horizon and no new alarm is raised. The monitor sees no padding.
- Padding alone leaves duration in: a clock still alarms only in runs long enough to reach its
  threshold. So the headline comparison cuts every run at the same frame `L`, among runs still
  going at `L`; there a clock is at chance by construction. Report how many runs ended before
  `L`, and fix `L` from calibration runs.

## Novelty

T1, T2, T2b, T3a and T5 are textbook. T3b and T4 are short arguments of our own, not claimed
as new results. Possible contribution: the combination for
spec-structured scores over raw topics, plus the experiment. A wider, still partial, search is
in [related_work_monitoring.md](related_work_monitoring.md): monitoring a belief over a hidden
Markov model is established work.

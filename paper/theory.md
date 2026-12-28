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
`P(τ_a < ∞) ≤ α`.

*Proof.* `S_k` is non-decreasing, so `{τ_a < ∞} = {S_T > q}`. If `m > n` the event is empty.
Otherwise `S_T > S_(m)` means `S_T` exceeds at least `m` of the `n` calibration scores, so its
rank from below among all `n+1` is at least `m+1` under any tie-breaking. By exchangeability
that rank is uniform, giving at most `(n+1−m)/(n+1) ≤ α`. ∎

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

## T3. Limits of earliness

**T3a.** For any monitor with `P0(τ_a < ∞) ≤ α` and any fixed `t`:
`P1(τ_a ≤ t) ≤ α + TV(P0^t, P1^t)`.

*Proof.* `A = {τ_a ≤ t}` is determined by the first `t` ticks. `P1^t(A) ≤ P0^t(A) + TV`, and
`P0^t(A) ≤ P0(τ_a < ∞) ≤ α`. ∎

**T3b.** If failing runs have the law of successful runs up to a fixed onset `ν`, then
`P1(τ_a < ν) ≤ α`: warnings before the onset are no more likely than false alarms.
*Proof.* T3a with `t = ν−1`, where `TV = 0`. ∎

A random or label-defined failure time `τ_f` cannot be substituted for `t` without a further
argument.

So the information in the observed topics caps the lead. If the contacts change only when the
object falls, no score on contacts warns earlier; a camera can only enlarge `TV`.

## T4. Never later than the hand-written rules

Let each rule `j` have a signed margin `r_j(o_k)` (negative iff violated), scales `σ_j > 0`,
`s_k = max_j −r_j(o_k)/σ_j`. The Boolean monitor fires at `τ_B = min{k : s_k > 0}`.

**(a)** If `q ≤ 0` then `τ_a ≤ τ_B` on **every** trace.
*Proof.* At `τ_B`, `S_k ≥ s_k > 0 ≥ q`. ∎

**(b)** If `q > 0` then at least `⌊(n+1)α⌋` calibration successes violate a hand-written rule.
*Proof.* `S_(m) > 0` puts at least `n−m+1 = ⌊(n+1)α⌋` scores above 0. ∎

So either the calibrated monitor dominates the Boolean one, or the Boolean one already spends
the whole false-alarm budget on successful runs.

**Scope.** Needs pointwise margins. The phase machine's counter checks (three-tick progress,
step bound) are not pointwise, and they decide most current verdicts: give them windowed margins
(minimum violation over the window; `k/m_i − 1` for a step bound) or leave them outside T4.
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

## Novelty

T1–T3 and T5 are known results. T4 is elementary. Possible contribution: the combination for
spec-structured scores over raw topics, plus the experiment. Not yet checked against the
literature beyond FAIL-Detect (arXiv 2503.08558) and Lindemann et al. (arXiv 2211.01539).

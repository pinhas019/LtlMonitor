"""Monte Carlo check of T1, T4 and T5 in ../theory.md. Stdlib only."""
import math
import random

rng = random.Random(0)


def scores(drift=0.0, ticks=30):
    """Pointwise scores of one run; > 0 means a hand-written rule is violated."""
    x, out = rng.gauss(-4, 1), []
    for _ in range(ticks):
        x += rng.gauss(drift, 0.3)
        out.append(x)
    return out


def threshold(cal, alpha):
    m = math.ceil((len(cal) + 1) * (1 - alpha))
    return math.inf if m > len(cal) else sorted(cal)[m - 1]


def first(s, q):
    return next((k for k, v in enumerate(s) if v > q), None)


n, alpha, trials, hits = 40, 0.1, 40000, 0
for _ in range(trials):
    cal = [max(scores()) for _ in range(n)]
    q = threshold(cal, alpha)
    test = scores()
    a, b = first(test, q), first(test, 0.0)
    hits += a is not None
    if q <= 0 and b is not None:  # T4a
        assert a is not None and a <= b
    if q > 0:  # T4b
        assert sum(c > 0 for c in cal) >= math.floor((n + 1) * alpha)
fpr = hits / trials
assert fpr <= (n + 1 - math.ceil((n + 1) * (1 - alpha))) / (n + 1) + 0.005, fpr

# T4 on both sides of q = 0 (the loop above only reaches q <= 0)
seen = set()
for _ in range(2000):
    shift = rng.uniform(0, 6)
    q = threshold(cal := [max(scores()) + shift for _ in range(n)], alpha)
    test = [v + shift for v in scores(0.1)]
    seen.add(q > 0)
    if q > 0:
        assert sum(c > 0 for c in cal) >= math.floor((n + 1) * alpha)
    elif first(test, 0.0) is not None:
        assert first(test, q) <= first(test, 0.0)
assert seen == {True, False}

n_f, delta, ok = 47, 0.2, 0
for _ in range(trials):
    lead = [rng.gauss(0, 1) for _ in range(n_f + 1)]
    ok += lead[-1] >= sorted(lead[:-1])[math.floor(delta * (n_f + 1)) - 1]
assert ok / trials >= 1 - delta - 0.005, ok / trials
print(f"OK: T1 false-alarm {fpr:.3f} <= {alpha}; T5 coverage {ok / trials:.3f} >= {1 - delta}")

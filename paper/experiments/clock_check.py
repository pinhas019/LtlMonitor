#!/usr/bin/env python3
"""How much can a sensor-free clock ("alarm after N frames") earn?

Usage: clock_check.py [DATA_DIR]   (no argument: self-check only)
Run lengths and outcomes are for the scorer only, never monitor input.
"""
import glob
import json
import os
import sys


def best_clock(success, fail):
    """Best balanced accuracy of 'alarm once the alarm record reaches N frames'."""
    def bacc(n):
        caught = sum(x > n for x in fail) / len(fail)
        quiet = sum(x <= n for x in success) / len(success)
        return (caught + quiet) / 2
    return max(bacc(n) for n in [0, *success, *fail])


def pad(lengths, horizon):
    """Alarm records extended to a fixed horizon (no sensor data is invented)."""
    return [max(x, horizon) for x in lengths]


def cut(lengths, at):
    """Only runs still going at frame `at`, each scored up to exactly that frame."""
    return [at for x in lengths if x >= at]


assert best_clock([1, 2], [3, 4]) == 1.0
assert best_clock(pad([1, 2], 4), pad([3, 4], 4)) == 0.5
assert best_clock(cut([3, 4], 3), cut([1, 5, 6], 3)) == 0.5

if __name__ == "__main__" and len(sys.argv) > 1:
    runs = {"success": [], "fail": []}
    for meta in glob.glob(os.path.join(sys.argv[1], "**/meta.json"), recursive=True):
        with open(meta) as m, open(os.path.join(os.path.dirname(meta), "data.json")) as d:
            runs[json.load(m)["outcome"]].append(len(json.load(d)["data"]))
    s, f = runs["success"], runs["fail"]
    horizon, at = max(s + f), min(s)
    print(f"runs: {len(s)} success, {len(f)} fail")
    print(f"as recorded:          clock {best_clock(s, f):.3f}")
    print(f"padded to {horizon:>5}:      clock {best_clock(pad(s, horizon), pad(f, horizon)):.3f}")
    print(f"cut at {at:>5}:         clock {best_clock(cut(s, at), cut(f, at)):.3f}"
          f"  ({len(f) - len(cut(f, at))} failures ended earlier)")

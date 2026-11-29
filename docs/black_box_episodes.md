# Monitoring a skill from the outside: description + sensor scheme + topics

The monitor never sees the system's code. For a new robot and skill it is given
exactly three things:

| input | form | example |
|---|---|---|
| **skill description** | plain text, written by the skill's owner | [`specs/descriptions/g1_bottle_grab.md`](../skill_monitor/specs/descriptions/g1_bottle_grab.md) |
| **sensor scheme** | JSON or free text: topics, message types, rates, each field's meaning, unit and frame | [`specs/descriptions/g1_sim_sensors.json`](../skill_monitor/specs/descriptions/g1_sim_sensors.json) |
| **topic data** | live topics, or a recorded episode replayed as topics | `Frames/rl_results_failed_20261111/` (not committed, 2 GB) |

From these two artifacts are derived. Both are hand-written for now; generating them
is the subject of a separate paper:

```
sensor scheme ──► adapter (adapters/g1_pick_place_sim.json) ──keys──┐
skill description ──────────────────────────────► spec (specs/formulas_g1_bottle_grab.json)
topics (/g1/state 50 Hz, head camera) ──► adapter ──sensor_eval/tick──► monitor ──► verdict, cause, t_detect
```

Two tests guard the chain (`tests/test_g1_bottle_grab.py`):

- the adapter reads only topics and fields the scheme declares
- the spec only uses keys the adapter provides (`core/spec_contract.py`)

Unknowns in the scheme are marked `TODO(ask)` and go to the system's owner. They are
never guessed: for example, the order of the six contact groups, and the quaternion
layout, which was inferred from the data.

## The adapter: what the scheme turns into

Four named extractors were added to `core/adapter_spec.py`, because field paths stop at
dicts and the quantities below only make sense relative to the episode start:

| extractor | what it does |
|---|---|
| `index` | one element of a JSON array |
| `count_above` | how many array entries exceed a value; used for contact groups > 0.3 N |
| `pose7_tilt` | tilt from vertical of `[x y z qw qx qy qz]` |
| `delta_from_first` | change since the first sample: lift on one axis, planar push on two. Stateful, and reset per episode by `AdapterSpec.reset()` |

`state_fresh` and `camera_fresh` come from the source clocks, not from fields. A source
gets the same 1 s window for its first message as it gets between messages.

## The spec

- **Properties:** `F(grasped && F(held_high))`.
- **Failure modes:** `bottle_knocked_over`, `bottle_fell`, `bottle_pushed_away`,
  `dropped_in_air`, `robot_fell`, `stack_silent`, `policy_stale`, `camera_silent`.
- **Terminal success:** `held_high` at the 25 s horizon the description states.

The monitor keeps ticking to that horizon even when the topics stop. That is how a
stack that goes quiet is caught.

## Replaying episodes as topics and evaluating

```bash
# real engine (needs spot) -- inside the monitor image:
docker run --rm -v $PWD:/work:ro -w /work --entrypoint bash skill-monitor/monitor:dev -c \
  'source /opt/ros/humble/setup.bash; export PYTHONPATH=/work:/usr/lib/python3.10/site-packages:$PYTHONPATH;
   python3 -m skill_monitor.sim.episodes eval Frames/rl_results_failed_20261111/rl_results_failed --out results.csv'

# live, for the console (needs a ROS graph):
python3 -m skill_monitor.sim.episodes play <ep_dir>
```

The labels in `failed_episodes.csv` are joined after the run. The monitor never
sees them.

### First result (2026-11-30, 129 failed episodes with raw data)

The clock is **sim time**. The dataset's `seconds` matches the `sim_time` span of each
episode to a median 0.02 s, while wall time drifts by up to 4 s. Camera frames carry
only wall stamps, so each frame is placed at the sim time of the last state record
written before it arrived.

| dataset reason | n | monitor cause |
|---|---|---|
| `bottle_fallen` | 53 | knocked_over 40, dropped_in_air 8, pushed_away 5 |
| `controller_stopped` | 46 | camera_silent 34, stack_silent 12 |
| `time_limit` (failed) | 27 | not_held_at_end 16, dropped_in_air 3, **SUCCESS 8** |
| `tracking_blocked` | 2 | stack_silent 2 |
| `recorder_closed` | 1 | stack_silent 1 |

- **Detection:** 121 of 129 episodes were flagged as failures.
- **No false-alarm rate yet.** Every episode here failed, so a monitor that always
  said FAILURE would score 129/129. The precision number needs the 93 successful
  episodes, whose raw data is not on this host.
- **"Cause agrees" uses a hand-made map** (`AGREES` in `sim/episodes.py`), written after
  the label counts had been seen:
  - fallen: tipped, fell, dropped or pushed
  - stopped, blocked or closed: stack, camera or policy silent
  - `time_limit`: not held at the end, dropped or pushed

  Under it, 121/129 agree. Of those, 16 are the `not_held_at_end` fallback and 49 are
  "a stream stopped".
- **The 8 "SUCCESS" episodes:**
  - **7 are exactly the manual rejects.** They pass the physical test and were rejected
    only for looking glitchy on video; a state-only spec cannot see that.
  - **1 is a labelling question** (`isaac_look/half_rl__varied_bottles/2213__tapered…/ep_0001`).
    Its own fields say grasped, held, `held_to_end=True` and `success_held: true`, yet
    `success=False` and it is not in `manual_rejects.csv`.
- **Timing:** a `bottle_fallen` episode is flagged at least 1.0 s (median 1.1 s) before
  the harness ends it. A stopped controller is detected 0.8 to 1.0 s after its last
  message, which is the 1 s freshness window.

### What this run is, and what it is not

- **It is** the real adapter fold (`SensorState`), the real rule evaluation and the
  real Spot automata, fed the episode's messages in arrival order, in one process.
- **It is not** a run through ROS. Nothing is published, and the evaluator and monitor
  nodes are not involved.
  - Execution phases are not evaluated; only formulas and failure modes are.
  - JPEG bytes are never read: the camera counts only as a stream that is alive or not.
  - `play` (publish an episode on the topics) is written but has not been run.
- **Live gap:** `state_fresh` and `camera_fresh` are computed by this runner from the
  source clocks. The live evaluator reports staleness as `__stale__` and writes no such
  keys, so on the live path they would sit at their `false` defaults and
  `stack_silent` and `camera_silent` would fire at once. Map `__stale__` into those
  keys before running live.
- **Spec authorship:** the author of the spec had seen the label counts and signal
  ranges and traced one failed episode before writing it. After the first run, the
  start-up rule for freshness was changed: a source now gets its window for the first
  message too. There is no held-out split.

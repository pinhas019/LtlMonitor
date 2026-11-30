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

## Architecture

UML (class, sequence, deployment): [uml/black_box_episodes.md](uml/black_box_episodes.md).

| piece | file | what it does | needs |
|---|---|---|---|
| episode → events | `sim/episodes.py` `events()` | turns `steps.jsonl` and `frames.jsonl` into (sim time, topic, message), the way a subscriber would receive them | stdlib |
| runner | `sim/episodes.py` `run()` | ticks at the adapter's 10 Hz to the 25 s horizon: fold → sensor values → APs → automata. It can record a per-tick trace | the monitor passed in |
| engine | `core/automata.py` `MultiMonitor` | one Büchi automaton per formula and failure mode | Spot |
| batch eval | `sim/episodes.py` `evaluate()` | every episode under a dataset dir → `results.csv` (+ `traces/*.json`); labels are joined after the run | Spot |
| viewer | `sim/viewer.py` + `viewer.html` | browse results and traces: camera frame, signals, every AP and failure mode over time | stdlib + a browser |
| live player | `sim/episodes.py` `play()` | publishes an episode on the adapter's topics, for the live console | rclpy (**never run**) |

Only the batch eval needs Spot, and Spot exists only in the monitor image. Everything
after it (the CSV, the traces, the viewer) runs on the plain host.

## Install

**Host** (tests and the viewer): Python ≥ 3.10, no other dependencies.

```bash
cd ~/skillMonitor
pip install -e '.[test]'        # or just run from the repo root: python3 -m ...
```

**Monitor image** (the real engine): `skill-monitor/monitor:dev`, ROS 2 Humble + Spot 2.12
built from source, about 10 minutes the first time. The tag is the one the compose
stacks use; the image already on the dev PC is that one, and this exact command has not
been re-run:

```bash
docker build -f deploy/Dockerfile.monitor -t skill-monitor/monitor:dev .
```

**Data:** a dataset dir laid out as `<...>/episodes/ep_NNNN/{steps.jsonl, frames.jsonl,
frames/*.jpg}`, with `failed_episodes.csv` at its root for the labels. The one used here
is `Frames/rl_results_failed_20261111/rl_results_failed/`, which is untracked (2 GB).

## Run

```bash
# 1. tests -- host, no ROS, no Spot (the engine is a stand-in)
python3 -m pytest tests/test_g1_bottle_grab.py; echo EXIT=$?

# 2. evaluate every episode with the real engine -- monitor image, ~45 s for 129 episodes
DATA=Frames/rl_results_failed_20261111/rl_results_failed
OUT=$PWD/output/episodes; mkdir -p $OUT
docker run --rm -u $(id -u):$(id -g) -v $PWD:/work:ro -v $OUT:/out -w /work \
  --entrypoint bash skill-monitor/monitor:dev -c \
  "source /opt/ros/humble/setup.bash; export PYTHONPATH=/work:/usr/lib/python3.10/site-packages:\$PYTHONPATH;
   python3 -m skill_monitor.sim.episodes eval $DATA --out /out/results.csv --traces /out/traces"

# 3. browse it -- host
python3 -m skill_monitor.sim.viewer $DATA --results $OUT/results.csv --traces $OUT/traces
# open http://127.0.0.1:8092  (--port N if 8092 is taken)

# live, for the console (needs a ROS graph; written, not yet run):
python3 -m skill_monitor.sim.episodes play <ep_dir>
```

Step 2 prints the summary below and writes one CSV row per episode (verdict, cause,
detection time, every failure mode's first violation time, the label) plus one trace
per episode (about 200 kB each, 27 MB for 129).

## The viewer

![episode viewer on a knocked-over bottle](img/episode_viewer.png)

- **Left:** every episode, with the monitor's verdict, its cause and detection time, and
  the dataset label. You can filter by label, verdict and whether the cause agrees, or
  search by path.
- **Top:** the monitor's verdict next to the dataset label. The label is marked as joined
  after the run, because the monitor never sees it.
- **Camera:** the head-camera frame at the current tick. The recorded JPEGs have R and B
  swapped; the page decodes each frame onto a canvas and swaps the two channels there
  (the files are untouched). Before any frame has arrived it shows the first one.
- **At this tick:** every sensor value the adapter produced, and the formulas violated
  so far.
- **Timeline:** lift, tilt, contact groups and shift as lines. Below them, every AP
  (green = true), then every failure mode and property (red from the tick the monitor
  ruled it violated). Click to seek, or ▶ to play at real time.
- **Deep link:** `#ep=<episode path>&t=<seconds>` opens an episode at a time. The URL
  updates as you pick one, so it can be pasted to someone else.

The viewer is read-only, binds to 127.0.0.1, and serves only the page, the results, the
traces and JPEGs under the dataset dir.

It is a separate page from the live console (`frontend/web.py`). The console renders
a live stream with no episode list and no scrubbing. Feeding it recorded episodes means
running `play` through the ROS path, which has the freshness gap described below.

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

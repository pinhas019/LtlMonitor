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

| dataset reason | n | monitor cause |
|---|---|---|
| `bottle_fallen` | 53 | knocked_over 40, dropped_in_air 8, pushed_away 5 |
| `controller_stopped` | 46 | stack_silent 28, camera_silent 18 |
| `time_limit` (failed) | 27 | not_held_at_end 17, dropped_in_air 3, **SUCCESS 7** |
| `tracking_blocked` | 2 | stack_silent 2 |
| `recorder_closed` | 1 | dropped_in_air 1 |

- **Detection:** 122 of 129 episodes were flagged as failures. The monitor's cause
  agrees with the label in 121 of 129.
- **The 7 called "SUCCESS":** these are exactly the 7 manual rejects. They pass the
  automatic physical test and were rejected only for looking glitchy on video. A
  state-only spec cannot see that; it is the case for an image channel.
- **Lead time:** a `bottle_fallen` episode is flagged a median of 1.1 s before the
  harness ends the episode.
- **Missing:** precision needs the 93 successful episodes, whose raw data is not on
  this host.

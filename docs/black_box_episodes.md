# Monitoring a skill from the outside: description + sensor scheme + topics

The monitor never sees the system's code. For a new robot and skill it is given
exactly three things:

| input | form | example |
|---|---|---|
| **skill description** | plain text, written by the skill's owner | [`specs/descriptions/g1_bottle_grab.md`](../skill_monitor/specs/descriptions/g1_bottle_grab.md) |
| **sensor scheme** | JSON or free text: topics, message types, rates, each field's meaning, unit and frame | [`specs/descriptions/g1_sim_sensors.json`](../skill_monitor/specs/descriptions/g1_sim_sensors.json) |
| **topic data** | live topics, or a recorded episode replayed as topics | `Frames/rl_results_failed_20261111/` (not committed, 2 GB) |

**Rule: raw sensor topics only** (the operator's, 2026-11-30). The monitor sees what a
real G1 could publish: camera, joint encoders, IMU, odometry, hand contact sensors.
Simulator ground truth (the bottle's world pose) and the stack's own outputs
(controller mode, VLA and RL internals) never reach a topic it subscribes to. The
object has to be perceived from the camera.

From these inputs two artifacts are derived. Both are hand-written for now; generating
them is the subject of a separate paper:

```
sensor scheme ──► adapter (adapters/g1_pick_place_sim.json) ──keys──┐
skill description ──────────────────────────────► spec (specs/formulas_g1_bottle_grab.json)
raw topics ──► adapter ──sensor_eval/tick──► monitor ──► verdict, cause, t_detect
```

### The raw topics

The recordings hold one JSON record per 50 Hz step. `raw_messages()` in
`sim/episodes.py` splits each record into the topics below, and is the only place a
recorded field can reach a topic. The names and types are **proposed** (`TODO(ask)` in
the scheme) until the system's owner confirms them.

| topic | type | recorded as | keys |
|---|---|---|---|
| `/g1/joint_states` | `sensor_msgs/JointState` | `body_q`, `body_dq` | liveness only |
| `/g1/hands/joint_states` | `sensor_msgs/JointState` | `hand_q` left ++ right | liveness only |
| `/g1/imu/gravity` | `geometry_msgs/Vector3Stamped` | `projected_gravity` | `gravity_z` |
| `/g1/odom` | `geometry_msgs/PoseStamped` | `root` | `pelvis_z` |
| `/g1/hands/contact_forces` | `std_msgs/Float32MultiArray` | `contact_forces` | `contact_groups` (> 0.3 N) |
| `/g1/head_camera/image_raw/compressed` | `sensor_msgs/CompressedImage` | `frames/*.jpg` | liveness; perception next |

The withheld fields are listed in the scheme's `withheld` block. Three tests guard the
rule and the chain (`tests/test_g1_bottle_grab.py`):

- every forbidden field is given a sentinel value, and the test checks that it never
  appears in any message
- the adapter and the spec name no forbidden field
- the adapter reads only topics and fields the scheme declares, and the spec only uses
  keys the adapter provides (`core/spec_contract.py`)

Unknowns in the scheme are marked `TODO(ask)` and go to the system's owner. They are
never guessed: for example, the order of the six contact groups, and the quaternion
layout, which was inferred from the data.

`<source>_fresh` comes from the source clocks, not from fields, through
`AdapterSpec.freshness_keys()`. The episode runner and the live evaluator both call it.
A source gets the same 1 s window for its first message as it gets between messages.

## The spec (raw topics, before camera perception)

- **Properties:** `F(grasped)`; a grasp is two contact sensors above 0.3 N.
- **Failure modes:** `robot_fell` (odometry + IMU), `sensors_silent`, `camera_silent`.
- **Phases:** Reach → Hold.
- **Terminal success:** still grasping at the 25 s horizon.

Until the camera is used, this spec cannot see the bottle: not whether it is lifted,
tipped, pushed or dropped. The monitor keeps ticking to the horizon even when the topics
stop, which is how a stack that goes quiet is caught.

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

## Live: an episode through the real chain, in the console

```bash
docker compose -p smep -f deploy/docker-compose.episode.yml up -d clock evaluator monitor console
# open http://127.0.0.1:8080, pick "camera" in the INPUT pane's raw-echo menu, then:
EPISODE=rl_results_failed_20261111/rl_results_failed/<...>/episodes/ep_0001 \
  docker compose -p smep -f deploy/docker-compose.episode.yml run --rm player
docker compose -p smep -f deploy/docker-compose.episode.yml down      # when done
```

![console during an episode](img/console_episode.png)

- **What runs:**
  - `player` publishes the episode on the raw topics at recorded pace.
  - `evaluator` (adapter `g1_pick_place_sim`) turns them into sensor values and APs at 10 Hz.
  - `monitor` runs the real Spot automata and phase machine, in `--passive` mode.
  - `console` is `frontend/web.py`.
  - It uses ROS domain 77 with DDS on loopback only, so nothing reaches the lab network.
  - The checked-out code is mounted read-only over each image, so no rebuild is needed.
- **The player starts and ends the episode for the passive monitor.** It sends `reset` once
  every topic has delivered its first message (≤ 0.2 s in), and `pause` at the 25 s
  horizon (`horizon_success.at_s`). A recording that stops early still goes quiet in
  front of the monitor; one that ran the full time does not trip "silent".
- **What the console shows:**
  - the automaton of every formula and failure mode, with its current state
  - the verdict and why
  - the phase, with its step count and bound
  - the head camera, through the raw echo at 1 Hz
- **Checked once, on `1955__round…/ep_0001`:** Reach → Hold at 3.2 s, when the grasp
  closes. At 6.9 s the grasp is lost and the Hold phase's progress condition fails, so
  the monitor reports FAILURE. That is the bottle being knocked out of the hand, caught
  live from the contact sensors alone.
- **Known gaps:**
  - The camera frame is shown as recorded, with R and B swapped. The echo has no decoder yet.
  - The echo's "N ticks old" counts against the clock's `seq` while the evaluator stamps
    its own; that is pre-existing (P3's clock migration).
  - The propositions pane is empty: the evaluator still answers on the legacy
    `/ltl/evaluations` topic, not `/monitor/observation`.
- **Two fixes this needed, both in shared code:**
  - The evaluator never called the adapter's `tick()`, so declarative adapters reported
    their schema defaults live. It now ticks every evaluation.
  - The evaluator ran at a fixed 1 Hz. It now runs at the descriptor's `tick_hz`; the
    navigation descriptors declare none, so they keep 1 Hz.

## Camera APs and the vision prompt (built, not yet sent)

The spec lists four camera APs, written from the skill description: `bottle_visible`,
`bottle_upright`, `bottle_in_hand` and `bottle_lifted` (`vision_aps`). They have no rule,
so nothing computes them from sensors; no formula reads them yet, so the live monitor
never asks for them.

`core/llm_prompt.py` generates the request from the spec:
- the skill context and the current phase
- one line per AP, using the AP's own description
- the head-camera frame
- a strict JSON schema: each AP must be `"true"`, `"false"` or `"cannot_tell"`
  (`cannot_tell` makes the AP unknown and is never a guess)

`parse_vision_answer` maps the reply back to values plus unknown APs.

**Not sent yet:** no vision model is called anywhere in the repo. Calling one needs
`OPENAI_API_KEY` and a model choice from the operator. The request body follows Chat
Completions structured outputs and must be checked against the current API reference
before the first call.

## The viewer: every episode, with the monitor, its verdicts, topics and spec

```bash
python3 -m skill_monitor.sim.viewer <dataset_dir> --results <out>/results.csv --traces <out>/traces
# open http://127.0.0.1:8092
```

`episodes eval --traces` writes one trace per episode, plus `monitor.json` with what
every episode was judged against: the spec, each formula's automaton graph (from Spot),
the adapter and the sensor scheme. The viewer needs neither Spot nor ROS.

![viewer, overview tab](img/episode_viewer.png)

- **Left:** every episode, with the monitor's verdict, its cause and detection time, and
  the dataset label. Filter by label, verdict and whether the cause agrees, or search
  by path.
- **Top, on every tab:** the episode's verdict, the verdict and phase at the current tick,
  and the dataset label (marked as joined after the run; the monitor never sees it).
  One time scrubber with ▶ (real time) drives all tabs.
- **Overview:**
  - The head camera at this tick. The recorded JPEGs have R and B swapped; the page
    swaps them back on a canvas, and the files are untouched.
  - Every sensor value.
  - A timeline: phase band, signals, every AP (green = true), then every formula and
    phase fault (red from the tick it is violated). Click it to seek.
- **Monitor:**
  - The verdict and phase at this tick, with the step count against its bound and the
    progress misses.
  - The faults so far.
  - **The whole spec as one automaton:** Spot's product of every formula and failure
    mode, the same one `monitor_node` builds at start-up (`CombinedSkillSpec`). It is
    stepped on every tick. The page shows:
    - the state being evaluated
    - the edge this tick's APs took (in blue) and the state it came from
    - the AP values it was decided on
    - **the violated AP**, read off Spot's edge labels: the APs whose current value
      falsifies every edge out of the state that avoids the rejecting sink. Once in
      the sink it shows both the AP the run entered it on (and when) and the APs that
      are false now. APs without a value are never blamed.
    - the edges out of the current state
    Phase faults come from the phase machine beside it, not from this automaton.
  - Every formula's own automaton, drawn the same way: the current state is filled, the
    transition taken this tick is blue, visited states are shaded, accepting states
    have a double ring and sinks are squares.
- **Topics:**
  - Each raw topic with its type, expected rate, messages this tick and in total, and
    the age of its last message (red past the freshness window).
  - The last message itself; for the camera, the frame.
  - The list of fields withheld from the monitor.
- **Test** (sidebar button, `#view=test`, `/api/metrics` = `episodes.metrics`): the
  monitor's episode verdict against the dataset's ground truth (`label_success`;
  episodes without one are left out). Failure is the positive class. Shows F1,
  precision, recall, accuracy, the TP/FP/FN/TN matrix, label reason → monitor cause,
  cause agreement, median lead (label time − detection time), manual rejects flagged,
  and the missed and false-alarm episodes (click to open). On this dataset every
  episode is a failure, so there are no negatives: FP is 0 by construction and
  precision and F1 are upper bounds. The panel says so.
- **Spec:**
  - The skill, its APs (rule, meaning and value now), properties and failure modes
    (status now), execution phases and end-of-episode conditions.
  - The adapter's keys, with their values now.
  - **Prompt that generates the spec** (`/api/spec_prompt`): what
    `describer/generate_formulas.formulas_prompt` sends to produce the APs, formulas
    and phases, built from `specs/descriptions/g1_bottle_grab.md` and the adapter's
    keys, plus the repair prompt. This spec was written by hand from the same
    description; the generator's rule 1 demands a sensor rule on every AP, so the camera
    APs are hand-added.
  - **The model's response** to that prompt, from `<traces>/spec_generation.json`:
    every call's reply (first reply plus repair rounds), the problems the spec contract
    still finds, and which APs are in both the generated and the hand-written spec, only
    in one, or only in the other. Record it with
    `python3 -m skill_monitor.sim.episodes genspec --model <model> --out <traces>/spec_generation.json`.
    The default endpoint is OpenAI, with the key read from `OPENAI_API_KEY`, which is
    only ever sent to `api.openai.com`. Until then the tab says no response is recorded.
    `--replies <dir>` is a file model for a model with no HTTP endpoint here: each
    call writes `prompt_N.txt`, someone answers it into `reply_N.json`, and re-running
    resumes the loop. **Recorded run (2026-11-30):** Claude Sonnet, as a Claude Code
    subagent that read only the prompt file, answered the prompt. Its first reply used
    `false` as a formula literal, so the check rejected it; one repair round fixed the
    formula, and the result passes the spec contract. Same rule under another name:
    `grasp_contact = grasped`, `camera_current = camera_live`. It has no camera APs.
    The record is kept at `skill_monitor/specs/generated/g1_bottle_grab_sonnet.json`. `episodes eval --spec <record or spec>` judges the episodes by another spec. At the
    25 s horizon it uses that spec's `terminal_success` when it has no `horizon_success`.
    Cause agreement is not judged for such a spec, because `AGREES` is keyed by the
    hand-written fault names. On the 129 episodes the Sonnet spec gets the same
    detection as the hand-written one: 121/129, F1 0.968 (an upper bound), and the same
    8 `time_limit` misses. Detection times are the same in 83 of the 121 episodes it
    catches and differ by −18 s to +12 s in the rest.
  - **Sent to a language model:** both texts for this tick, rendered by
    `core/llm_prompt.py`, the builder the evaluator itself calls.
    - *Text model:* the evaluator's prompt for APs without a rule that the monitor needs.
      Today there are none, and the page says so.
    - *Vision model:* the instruction, the answer schema and the full request body for
      the camera APs (`vision_aps` in the spec). It includes the current phase and names
      the frame.
- **Deep link:** `#ep=<path>&t=<s>&tab=<overview|monitor|topics|spec>`. The URL follows
  the page, so it can be pasted to someone.

![viewer, monitor tab](img/episode_viewer_monitor.png)

The viewer is read-only, binds to 127.0.0.1, and serves only the page, the results, the
traces and JPEGs under the dataset dir.

**Offline, the run continues after the first fault**, so the timeline shows everything
that went wrong. The live monitor goes idle at the first fault instead; the episode's
verdict and cause are the first fault in both.

It is a separate page from the live console (`frontend/web.py`, the section above): the
console shows one run as it happens, the viewer every recorded run with scrubbing.

### Result on raw topics only (2026-11-30, 129 failed episodes with raw data)

The offline runner steps the same phase machine as the live monitor
(`core/phase_machine.py`), and phase faults count as failures, as they do live.

| dataset reason | n | monitor cause |
|---|---|---|
| `bottle_fallen` | 53 | phase:Hold:progress 36 (grasp lost), camera_silent 15, sensors_silent 2 |
| `controller_stopped` | 46 | camera_silent 34, sensors_silent 12 |
| `time_limit` (failed) | 27 | phase:Reach:timeout 14 (never grasped), phase:Hold:progress 5, **SUCCESS 8** |
| `tracking_blocked` | 2 | sensors_silent 2 |
| `recorder_closed` | 1 | phase:Hold:progress 1 |

- **Flagged:** 121 of 129.
- **Falls:** 36 of the 53 are caught by their effect on the contact sensors: the grasp
  goes away while the Hold phase requires it, at least 0.6 s (median 1.1 s) before the
  recording ends. The other 17 are caught only because the recording stops. The
  monitor cannot see the bottle until the camera is used.
- **8 "SUCCESS":** the 7 manual rejects and the contradictory `2213__tapered…/ep_0001`.
- **"Cause agrees" is 103/129** under the hand-made `AGREES` map (written after seeing the
  labels); a fall agrees only through `phase:Hold:progress`.
- **No false-alarm rate:** every episode here failed (see below).

**Superseded:** an earlier run used the bottle's simulator pose and the stack's outputs,
which the rule now forbids. It flagged 121/129, with fall causes such as `knocked_over`
detected at least 1.0 s (median 1.1 s) before the episode ended. That number used
privileged state and is kept only as a reference; the paper does not quote it as a
result. The paper (`paper/`, branch `paper/ral-draft`) quotes the raw-topics run above,
regenerated into `paper/data/` by the same command.

### What this run is, and what it is not

- **It is** the real adapter fold (`SensorState`), the real rule evaluation and the
  real Spot automata, fed the episode's messages in arrival order, in one process.
- **It is not** a run through ROS. Nothing is published, and the evaluator and monitor
  nodes are not involved.
  - Execution phases are evaluated by the same phase machine as live (`core/phase_machine.py`).
  - JPEG bytes are never read: the camera counts only as a stream that is alive or not.
  - `play` (publish an episode on the topics) is written but has not been run.
- **Live freshness:** the live evaluator now writes the same `<source>_fresh` keys
  (`AdapterSpec.freshness_keys`), so the earlier gap is closed in code. It has not
  been run live yet.
- **Spec authorship:** the author of the spec had seen the label counts and signal
  ranges and traced one failed episode before writing it. After the first run, the
  start-up rule for freshness was changed: a source now gets its window for the first
  message too. There is no held-out split.

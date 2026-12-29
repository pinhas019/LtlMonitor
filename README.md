# Skill Monitor

Runtime progress monitoring for robot skills. A free-language description of a
skill is compiled into a monitor — progress states, LTL guards, failure modes —
which then watches the skill execute and reports where it is and where it is
going wrong.

The engine is skill-agnostic: navigation and manipulation differ only in their
generated spec, not in any code here.

## Start here

| document | what it answers |
|---|---|
| [docs/architecture.md](docs/architecture.md) | what the services are, which tier each runs on, where every artifact lives, and why the monitor cannot tell a real robot from Isaac Sim |
| [docs/one_tick.md](docs/one_tick.md) | the same system in UML — component, deployment and class diagrams — then one tick traced call by call from the clock pulse to the zero `Twist`, with the as-built/as-designed gap named |
| [docs/api.md](docs/api.md) | the wire contract — every `/monitor/*` payload, the clock API, the gateway API |
| [docs/clocking.md](docs/clocking.md) | the tick: when it starts, when it ends, and what "not enough data" means |
| [docs/packages/](docs/packages/README.md) | one implementable brief per work package, with inputs, outputs and acceptance criteria |

## Layout

Layers are one-directional — `core` knows nothing about the layers above it.

| directory | what lives here | may import |
|---|---|---|
| `skill_monitor/core/` | **Logic.** Büchi automata, the phase machine (`phase_machine.py`, shared by the live monitor and the episode runner), every prompt sent to a language model (`llm_prompt.py`), the spec-contract oracle, guard/geometry helpers. No ROS, no Tk, no network. | stdlib, spot |
| `skill_monitor/backend/` | **ROS layer.** Monitor + evaluator nodes, and the skills node. | core; `skills_node.py` also describer |
| `skill_monitor/backend/adapters/` | The declarative adapter (msg lookup + decoders) and the older hand-written ones. | core |
| `skill_monitor/adapters/` | One JSON **descriptor per embodiment**: sensor schema + which topic field feeds which key. Data, not code. | — |
| `skill_monitor/frontend/` | **Operator surface.** Skill Center control panel. | core (via ROS topics only) |
| `skill_monitor/describer/` | Free-language description → validated spec. | core |
| `skill_monitor/specs/` | The specs. Reach them with `skill_monitor.spec_path("g1")`. `specs/descriptions/` holds the plain-text skill descriptions and sensor schemes they are written from. | — |
| `skill_monitor/sim/` | Recorded episodes replayed as topics, the monitor evaluated over them, and the episode viewer ([docs/black_box_episodes.md](docs/black_box_episodes.md)). | core |
| `tests/` | Pure-python, no ROS, no hardware. | all |
| `deploy/` | One Dockerfile per service (monitor, evaluator, clock, gateway, supervisor, describer, skill center, test), one for the local model that writes specs (`Dockerfile.llm`, [docs/skills.md](docs/skills.md)), and the compose stacks. | — |
| `sim/` | MuJoCo + Nav2 verification harness. | — |

The split that matters: **adapter = per embodiment, spec = per skill.** Two skills
on one robot share an adapter and differ only in `formulas_<skill>.json`. That is
what keeps the engine unchanged across skills.

## The wire contract

Everything a client needs is published as plain JSON on `/monitor/*` topics (tick,
observation, verdict, adapter, manifest, command, load_spec, spec_status, status, skills), so
nothing that watches a monitor has to import this package, share its filesystem, or
know the skill. The names live in `core/api.py`; every payload is in
[docs/api.md](docs/api.md). The manifests are latched, so a panel that connects
mid-mission gets them immediately.

## Adding a robot

Write `skill_monitor/adapters/<name>.json`: a schema (or a reference to a shared
one) and one entry per topic saying which field becomes which sensor key. Field
paths and a handful of named extractors (`quat_to_roll_pitch`, `min_range_points`,
`stuck_streak`, …) cover the plumbing; anything needing real math is a named
function in `core/adapter_spec.py`, not more JSON. It is validated on load — a step
writing a key the schema does not declare fails immediately.

## Following a robot's own skills

A host that announces its skills needs no spec written by hand: with a `skills` section in
the host config the monitor discovers them live, has a spec generated and checked for each,
and judges whichever one runs. [docs/skills.md](docs/skills.md).

## Adding a skill on a system whose code you cannot see

Given a skill description, a sensor scheme (JSON or free text) and topic data, write
the adapter from the scheme and the spec from the description. The worked example
is the G1 bottle grasp, evaluated over 129 recorded episodes and browsable in an episode
viewer: [docs/black_box_episodes.md](docs/black_box_episodes.md) (architecture, install,
run, the viewer), with UML in [docs/uml/black_box_episodes.md](docs/uml/black_box_episodes.md).

## Install

```bash
pip install -e '.[test]'  # or, on an older setuptools, from the repo root:
echo "$PWD" > "$(python3 -c 'import site;print(site.getusersitepackages())')/skill-monitor.pth"
```

`core/` needs only the stdlib, so the tests run anywhere. `backend/` needs a ROS 2
environment, and the monitor engine needs Spot — both supplied by the Docker
images in `deploy/`, not by pip.

## Run

```bash
python3 -m pytest; echo EXIT=$?                     # ~1240 tests, no ROS, no Spot
python3 -m skill_monitor.frontend.web --mock              # browser console, simulated monitor, :8080
python3 -m skill_monitor.frontend.web                     # browser console on the real ROS graph
python3 -m skill_monitor.frontend.skill_center            # older Tk control panel
python3 -m skill_monitor.frontend.skill_center --mock     # simulated monitor, no ROS
python3 -m skill_monitor.frontend.skill_center --mock --mock-llm   # …and no LLM
python3 -m skill_monitor.backend.monitor_node   --formulas-file skill_monitor/specs/formulas_g1.json --passive
python3 -m skill_monitor.backend.evaluator_node --host-config host.yaml   # see "Integrating a host"
python3 -m skill_monitor.sim.episodes eval <dataset_dir> --out results.csv --traces traces/  # needs spot
python3 -m skill_monitor.sim.viewer <dataset_dir> --results results.csv --traces traces/       # per-episode monitor, verdicts, topics, spec :8092
python3 -m skill_monitor.sim.episodes play <ep_dir>                          # needs rclpy
docker compose -p smep -f deploy/docker-compose.episode.yml up -d clock evaluator monitor console  # live chain + console :8080
EPISODE=<ep dir under Frames/> docker compose -p smep -f deploy/docker-compose.episode.yml run --rm player
```

Build the images from the repo root (build context must be the root, so the whole
package is copied):

```bash
docker build -f deploy/Dockerfile.monitor   -t skill-monitor/monitor:dev   .
docker build -f deploy/Dockerfile.evaluator -t skill-monitor/evaluator:dev .
```

## Integrating a host

This repo is standalone and names no robot's topics. A host integrates a **release**
(`VERSION`, tag `v<VERSION>`) through two YAML files:

- **The contract, shipped here** (generated from the code, checked by
  `tests/test_interface.py`; regenerate with `python3 -m skill_monitor.interface`):
  - `skill_monitor/interface/inputs.yaml`: per adapter profile, the input **slots**:
    message type, decode, QoS, required or optional, expected rate and max age, the
    fields read (for a JSON status: the keys), and the keys each one provides.
  - `skill_monitor/interface/outputs.yaml`: the `/monitor/*` topics, their direction,
    QoS and payload (specified in `docs/api.md`), plus the commands a host may publish.
- **The host config, written by the host** (`skill_monitor/host_config.py`):

  ```yaml
  interface: 1
  adapter: real_g1
  spec: formulas_g1.json
  tick_hz: 1.0
  inputs:
    odom:   {topic: /my_robot/odom}
    points: {topic: /my_robot/points, qos: sensor_data}
    status: {topic: /my_robot/nav_status}
  ```

  `python3 -m skill_monitor.host_config check host.yaml` validates it. Unknown keys or
  slots, a wrong `interface`, and required slots left unbound are errors. An optional
  `skills` section follows the host's own skills ([docs/skills.md](docs/skills.md)).

**One container** for hosts that run one container per component:
`deploy/Dockerfile.robot` (clock + evaluator + monitor `--passive`, plus the skills node
when configured, started by `deploy/robot_entry.sh`). Input: the host config at `MONITOR_CONFIG`. Outputs: the
contract's topics, plus verdict records under `OUTPUT_DIR`. A config that does not
validate stops the container before any node starts. It does not include the
intervention supervisor: a zero Twist on `/cmd_vel` is not a stop where another node
streams `/cmd_vel`.

```bash
docker build -f deploy/Dockerfile.robot -t skill-monitor/robot:1.1.0 .
# or straight from a release: docker build -f deploy/Dockerfile.robot https://github.com/pinhas019/LtlMonitor.git#v1.1.0
docker run --rm --network host -v "$PWD/host.yaml:/etc/skill_monitor/host.yaml:ro" \
    -v "$PWD/data:/data" skill-monitor/robot:1.1.0
```

## History

This was `minigrid/envs/cst/ltl_monitor`, a submodule of the MiniGrid repo. It is
now standalone; MiniGrid imports it as an installed package. `docs/README_legacy.md`
is the previous README, written against the flat layout — file names there are
stale, the concepts are not.

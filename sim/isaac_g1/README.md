# sim/isaac_g1: the G1 with sensors in Isaac Sim 6.0.1, streamed over WebRTC

Status (2026-12-29): the offline tests pass. **Not yet run in Isaac Sim, image not built.**
No ROS topics and no walking yet (the pelvis is pinned). The full-stack plan is in [PLAN.md](PLAN.md).

## Parts

| part | code | config | knows about |
|---|---|---|---|
| robot model | `robot.py` | `configs/robot/` | links, and named mounts such as `head_camera` |
| environment | `env.py` | `configs/env/` | floor, lights, obstacles, start pose |
| sensors | `sensors/` | `configs/sensor/` | their own optics or beams, and a mount *name* |
| stream | `stream.py` | `configs/app/`, `stream:` | address and ports |
| app | `__main__.py`, `config.py` | `configs/app/` | which parts run together |

Parts never import each other; only `__main__.py` sees them all. A sensor asks for a mount by
name and the robot config says which link and pose that is, so a new robot is one new file:

- **Robot:** add `configs/robot/<name>.yaml` with the same mount names, run `--set robot=<name>`.
- **Map:** add `configs/env/<name>.yaml`, run `--set env=<name>`. Maps are the MuJoCo sim's files.
- **Sensor:** add `configs/sensor/<name>.yaml` and list it in `configs/app/`. A new *kind* of
  sensor is a class in `sensors/` with `@SENSORS.register(...)` and a line in `sensors/__init__.py`.
- **One value:** `--set stream.signal_port=49200`, `--set sensors.mid360.beams=32`.

## Run (on a cluster GPU node)

    ./run.sh                    # stream; prints the address for the WebRTC client
    ./run.sh --check /tmp/g1    # check each sensor, write result.json and PNGs, exit

`run.sh` runs this checkout inside the stock Isaac image. `ISAAC_ROOT`, `ISAAC_SIF` and
`ISAAC_BINDS` set the host paths. Pass/fail is `ok` in `result.json`, not the exit code.

## Image

**Build only on the cluster**, never on a dev PC. In a job, from `sim/`:

    apptainer build --build-arg BASE_SIF=$HOME/isaac/sif/isaac-sim_6.0.1.sif g1.sif isaac_g1/isaac_g1.def

Open: started without `run.sh`, the image has no writable `kit/cache`, which the renderer
needs. That must be solved before handing out a single file.

## Test

    python3 -m pytest sim/isaac_g1/test_isaac_g1.py    # no Isaac, no GPU

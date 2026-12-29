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

## Build and deploy on the cluster

**Build only on the cluster**, never on a dev PC. On the login node:

    cd ~/skillMonitor && git fetch origin && git switch sim/feat-isaac-g1 && git pull --ff-only
    sbatch sim/isaac_g1/cluster/job.sh          # log: isaac-g1-<job>.log

One job, up to 5 h: `check` (sensors, stock image) -> `build` -> `check-image` -> `stream`. The
first failure ends it. Pass step names to run only some, e.g. `... job.sh check`.

- The log prints the stream address; open it in the Isaac Sim WebRTC Streaming Client.
- Check pictures and `result.json`: `~/isaac/checks/<job>/`.
- Image: `~/isaac/sif/g1-isaac.sif`, with a `.sha256`. Revert: `mv g1-isaac.sif.prev g1-isaac.sif`.
- Partition, GPU and time are the `#SBATCH` lines in `cluster/job.sh`; the paths are variables.

## Run by hand (on a GPU node)

    ./run.sh                              # this checkout's code in the stock image
    G1_SIF=/path/g1-isaac.sif ./run.sh    # the code in the built image
    ./run.sh --check ~/g1-check           # pass/fail is "ok" in result.json, not the exit code

## On a teammate's PC (after the image has passed `check-image`)

Needs apptainer, NVIDIA driver >= 595.58.03 and an RTX 4080 / 16 GB or better. The image is the
only file to hand out; it carries its own launcher, which gives Isaac the writable cache it needs:

    apptainer exec g1-isaac.sif cat /opt/sim/isaac_g1/run.sh > g1.sh && chmod +x g1.sh
    G1_SIF=$PWD/g1-isaac.sif ./g1.sh      # then connect the client to 127.0.0.1 or the PC's address

The image contains NVIDIA's Isaac Sim: check its licence before sharing outside the team.

## Test

    python3 -m pytest sim/isaac_g1    # no Isaac, no GPU, builds nothing

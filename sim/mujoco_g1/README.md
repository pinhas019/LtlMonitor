# sim/mujoco_g1: the monitor on a walking MuJoCo G1, all in containers

The skill monitor (1.0.0, adapter `real_g1`, spec `formulas_g1.json`) watches the
awesome-humanoid robot stack drive a simulated G1. The ROS side is the stock
[`mujoco_ros2_control`](https://github.com/ros-controls/mujoco_ros2_control) (apt,
Humble 0.1.4) and its plugins. There is no hand-written bridge.

```
UDP <3f> --> loco (awesome-humanoid robot/src/loco_server.py, unchanged, mounted :ro)
                 |  LocoClient, DDS "loco" on lo, domain 7
                 v
              policy (Unitree motion.pt, 50 Hz) --/position_controller/commands--> sim
                 ^                                                                  |
                 +--------------------- /odom, /joint_states -----------------------+
sim: mujoco_ros2_control (headless) + CameraPlugin (EGL) + ExternalWrenchPlugin
     + depth_image_proc --> /depth_anything/points --> monitor (skill-monitor/robot)
```

| file | what |
|---|---|
| `Dockerfile` | `--target sim` (apt mujoco_ros2_control, plugins, depth_image_proc) and `--target policy` (torch CPU, unitree_sdk2py). Unitree's MJCF and `motion.pt` are fetched at pinned commits; the policy is checked against sha256 `cf668f75…` |
| `make_scene.py` | Unitree's MJCF to the scene and ros2_control URDF, at image build: motors become position actuators with the policy's KP/KD; leg armature/damping/frictionloss; head camera pitched 40°; robot geoms moved to group 3, which the camera does not render; `stand` keyframe; obstacles from `scene.yaml` |
| `check_walk.py` | runs at policy-image build and fails the build unless the robot stands 10 s and walks ≥ 1 m in 5 s |
| `walk_policy.py` | the policy, with no ROS dependency |
| `policy_node.py` | ROS node plus the DDS `loco` service; refuses ROS domain 0 or a non-localhost graph |
| `loco_service.py` | `LocoState` (7001/7101/7105, 1 s dead-man); `serve()` refuses DDS domain 0 or any iface but `lo` |
| `ros/` | `sim.launch.py`, `controllers.yaml` (500 Hz, forward position controller), `plugins.yaml` |
| `monitor/host.yaml` | monitor host config with the stack's own topic names |
| `harness.py` | end-to-end check (compose service `harness`) |
| `test_*.py` | mocked unit tests, run at policy-image build |

## Run

```bash
cd sim/mujoco_g1
docker compose build
docker compose up --abort-on-container-exit --exit-code-from harness   # exit 0 = PASS
docker compose up sim policy loco monitor                              # just run it
```

Then drive it like the control node would: UDP `struct.pack("<3f", vx, vy, wz)` to
`127.0.0.1:18891`.

- **Monitor image.** `skill-monitor/robot:dev` is built from skillMonitor
  `deploy/feat-thor-row` (f847b02, VERSION 1.0.0); override it with `MONITOR_IMAGE`.
- **awesome-humanoid checkout.** Comes from `AWESOME_HUMANOID` (default `~/awesome-humanoid`).
- **One user and one private IPC namespace for every container.** Containers run as
  `SIM_UID`:`SIM_GID` (default 1000:1000) and share the `sim` container's IPC namespace.
  Fast DDS shared memory does not cross users: a root container discovers the others'
  topics but never receives their data. The namespace is private rather than
  `ipc: host` because killed participants left segments in the host's `/dev/shm`, and a
  later run hung on them. As a result, a ROS tool on the host sees the topics but gets
  no data. Inspect from inside instead:
  `docker compose run --rm --no-deps harness bash -c 'source /opt/ros/humble/setup.bash; ros2 topic echo /odom'`.
- **Monitor records.** They go to `var/monitor/`, which ships with a `.gitkeep` so that
  docker does not create it as root.

## Harness: what PASS means

1. **Live.** A `/monitor/verdict` arrives with no stale sources, and `fell_over` is ACCEPTED.
2. **Walk.** vx 0.5 for 4 s through `loco_server` covers ≥ 1 m on `/odom`. The robot
   stays up, and `fell_over` stays ACCEPTED in every verdict.
3. **Push.** `ExternalWrenchPlugin` applies 600 N on +y at the pelvis for 0.3 s.
   `fell_over` must leave ACCEPTED, and the intervention must become something other
   than CONTINUE.

Results on the dev PC (2026-12-09), 3/3 PASS:
- **Walk.** 2.32, 2.22 and 2.41 m in the three runs.
- **Push.** `fell_over` VIOLATED, verdict VIOLATED, intervention ABORT.
- **Build check.** `check_walk.py` stands 10 s and walks 2.20 m in 5 s.
- **Standing drift.** Under ROS control, standing drifts about 0.07 m/s at zero command.
  The policy reads state over DDS, one tick late.

## Gotchas that shaped the stack

- **Unitree inputs.** `unitree_sdk2py` is not on PyPI, and a pip install from git drops
  its `g1/`, `b2/` and `h1/` (no `__init__.py`). The image uses a pinned checkout on
  `PYTHONPATH`, the commit the dev PC runs.
- **Point-cloud QoS.** `depth_image_proc` publishes best-effort on Humble, but the
  monitor subscribes reliable. A stock `topic_tools relay` with `qos_overrides`
  republishes it.
- **Startup order.** The sim runs from launch, so the robot has fallen before the policy
  is up. `policy_node` calls `reset_world` to the `stand` keyframe, then marks itself
  healthy. `loco` and `monitor` wait on that, because otherwise `fell_over` latches at
  startup.
- **Wrench body name.** `ExternalWrenchPlugin` reads the body name from
  `wrench.header.frame_id`, and the force is in the body frame.
- **Network.** `archive.ubuntu.com` gives hash mismatches from this network. The image
  uses the `il.` mirror, no by-hash, and retries.

## Known limits

- **`/path_manager/status` is a stand-in.** `harness.py` publishes it as `AUTOMATIC` /
  `following`, because the pc navigator does not run against the sim. The nav formula
  and the phase are not evidence.
- **`/odom` comes from mujoco_ros2_control's free joint.** Its twist linear is in the
  world frame and its angular in the body frame. The real sportmode odom bridge may
  differ. The monitor's `fell_over` uses only the pose.
- **The depth cloud excludes the robot's own body.** Robot geoms are hidden from the
  camera, so the cloud never contains the robot. Sky pixels come back at the far plane.
  The cloud is raw optical points from a camera pitched 40° down, which is what the pc
  publishes at the neutral head pose. The monitor's `real_g1` remap does not undo that
  pitch.
- **`collision_imminent` is not verified.** Measured on the ray-cast version of this
  camera, `collision_risk` fires only within about 0.3 m of the pelvis.
- **No viewer.** It runs headless. The GUI needs X11 in the container.
- **Arms.** They are held at 0 by stiff position actuators. Velocity is accepted in any
  FSM state.
- **Untested here.** `g1_mode.py` (`Start()`, api 7107).
- **Not simulated.** Livox lidar and IMU, `rt/lowstate`, hands.
- **Standing drift.** At zero command the policy drifts (about 0.4 m over 10 s).

## Next

1. Run the pc navigator against the sim, so that `/path_manager/status` is real.
2. A `collision_imminent` scenario that walks toward `scene.yaml`'s wall.
3. Livox: `Mujoco3dLidarPlugin` gives `/livox/lidar` without new code.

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
     + depth (pc Depth Anything) --> /depth_anything/points --+
     + t265_odom.py --> /t265/odom/sample -------------------+--> monitor (skill-monitor/robot,
                                                                  monitor/host.yaml = the robot's bindings)
```

## Quick start on another pc

**You need:** Linux with an X11 desktop, docker + docker compose v2, about 20 GB free disk,
a GitHub token with read access to the CBG-HUMANOID repos, and for Depth Anything at
full speed an NVIDIA GPU with its driver and the NVIDIA container toolkit
(`docker info | grep -i nvidia` shows a runtime). No GPU: drop `-f docker-compose.gpu.yml`
below; the camera input then runs ~1.3 s per frame (the lidar input is unaffected).

**1. Get the code** (the sim lives on this branch):

```bash
git clone -b sim/feat-mujoco-g1-loco git@github.com:pinhas019/LtlMonitor.git
cd LtlMonitor/sim/mujoco_g1
```

**2. Point the containers at your desktop and user** (every new shell, or put it in `~/.bashrc`):

```bash
export DISPLAY=${DISPLAY:-:0}
export XAUTHORITY=${XAUTHORITY:-$HOME/.Xauthority}
export SIM_UID=$(id -u) SIM_GID=$(id -g)
C="-f docker-compose.yml -f docker-compose.console.yml -f docker-compose.gpu.yml -f docker-compose.maze.yml -f docker-compose.view.yml"
```

**3. Build the images** (once, ~20–30 min; again after a `git pull`):

```bash
docker compose $C build
# outside Israel, if apt is slow or fails: add --build-arg UBUNTU_MIRROR=http://archive.ubuntu.com
```

**4. Fetch the live robot/pc code, the Depth Anything weights and the interfaces** (once):

```bash
GH_TOKEN=<your token> docker compose $C run --rm live     # or GH_TOKEN=$(gh auth token)
```

**5. Start it:**

```bash
xhost +SI:localuser:$(id -un)        # lets the containers open windows on your X display
docker compose $C up -d sim policy g1 console panel
```

Three windows open: **MuJoCo** (the robot, in the maze), the **Viewer** panel, and the
**G1 console**, which runs START ALL by itself; the nav app (**Metric Map App**) follows.
The robot is ready when `docker logs mujoco_g1-policy-1` says `standing 2 s under the
policy: ready`.

**6. Drive it.**
- In the G1 console, start the **lidar** row if you want the MID-360 (START ALL leaves it
  off, as on the real pc).
- In the app's **Setup** tab, pick the input: the camera (default, Depth Anything) or
  **livox lidar**. Place waypoints and go, as on the real robot.
- **Viewer panel:** **Reset robot** puts it back on its feet at the start; pick a map
  (wall, maze, rooms) and **Load map** to switch (the robot resets on the new map).
- In the MuJoCo window press `3` to show/hide the robot's own geometry group.

**Pick and place** (the pc's box pick, `pick_place`, on the live code):
- Start on the pick map: in `C`, use `-f docker-compose.pick.yml` instead of
  `-f docker-compose.maze.yml` (or choose **pick** in the Viewer panel and **Load map**).
  The robot stands in front of a table with the pc's red box, black X marks on its face.
- The console's `local/pick_place.yaml` is seeded with `camera: g1_head` (the release ships
  `none`, so no pick sees anything). It is seeded once: on a `var/` from before this, delete
  `var/g1console/pc/pick_place.yaml` and restart to re-seed.
- Start a pick from the nav app's **Pick & place** tab (or a `grasp_here` recipe): the
  console turns the **arm** row on (the release's `arm_server`, which the sim answers on
  `rt/arm_sdk`), the skill looks, plans (CPU; there is no GPU planner image), takes the
  arms, closes both hands until they touch the box, lifts and holds. `place_here` puts it down.
- Checked without the console (the pc's `BoxPickSkill` + the real `arm_server`, isolated
  stack): pick held 5/5, lift 7.1 cm, place put it back upright. Not yet run from the app's
  tab. Limits: docs/system.md, the pick map.

**7. Stop:** `docker compose $C down` (closing the MuJoCo window only stops the sim).
**Restart everything:** `docker compose $C up -d --force-recreate sim policy g1 console panel`.

**If something is off:**

| symptom | do |
|---|---|
| windows do not open / "cannot open display" | check `echo $DISPLAY $XAUTHORITY`, run the `xhost` line, restart |
| permission errors under `var/` | `SIM_UID`/`SIM_GID` not set to your user before step 4: set them, `sudo rm -rf var`, redo 4 |
| robot falls, policy keeps resetting | `docker logs mujoco_g1-policy-1 \| tail`; press Reset robot; a heavily loaded pc makes it worse |
| lidar input shows nothing | the console's lidar row must be running; after a map switch re-select "livox lidar" if the app's lidar input died (pc release bug, awesome-humanoid-pc PR #72) |
| camera input "waiting for color" | restart everything (the sim must start with `ros/fastdds.xml`, which compose sets) |

Nothing reaches a real robot: every address is loopback. Details: [docs/system.md](docs/system.md).

| file | what |
|---|---|
| `Dockerfile` | `--target sim` (apt mujoco_ros2_control, plugins, depth_image_proc) and `--target policy` (torch CPU, unitree_sdk2py). Unitree's MJCF and `motion.pt` are fetched at pinned commits; the policy is checked against sha256 `cf668f75…` |
| `make_scene.py` | Unitree's MJCF to the scene and ros2_control URDF, at image build: motors become position actuators with the policy's KP/KD; leg armature/damping/frictionloss; head camera at the real D435i's hand-eye calibration (pelvis, 47.54° down); robot geoms moved to group 3, which the camera does not render; `stand` keyframe; obstacles from `scene.yaml` / `maze.yaml` |
| `check_walk.py` | runs at policy-image build and fails the build unless the robot stands 10 s and walks ≥ 1 m in 5 s |
| `walk_policy.py` | the policy, with no ROS dependency |
| `policy_node.py` | ROS node plus the DDS `loco` service; refuses ROS domain 0 or a non-localhost graph |
| `arm_sdk.py` | `ArmSdk`: the firmware's arm handover for the release's `arm_server.py`: `rt/lowstate` out (29 motors, IMU), `rt/arm_sdk` in, upper-body targets blended by `motor_cmd[29].q`; on the loco service's DDS domain |
| `loco_service.py` | `LocoState`: every loco api the live robot code calls (GET 7001-7005, SET 7101-7105 and 7107 speed mode), the FSM (0 zero, 1 damp, 4 lock, 500 normal, 801 run; velocity only in 500/801/802) and the 1 s dead-man; `serve()` refuses any iface but `lo` (domain 0 on lo: console mode) |
| `docker-compose.pick.yml`, `maps/pick.yaml` | the pick scene: table, the pc's X-marked box (free body, handles), Inspire hands |
| `docker-compose.view.yml` | overlay that opens the MuJoCo viewer on the host's X display |
| `ros/` | `sim.launch.py` (`SIM_HEADLESS`), `controllers.yaml` (500 Hz, forward position controller), `plugins.yaml` |
| `monitor/host.yaml` | monitor host config: the robot's own bindings (= config `pc/skill_monitor.yaml`) |
| `harness.py` | end-to-end check (compose service `harness`) |
| `docker-compose.operator.yml` | the nav GUI + G1 console on X, with `control_layer`; `nav/operator_overlay.yaml`, `nav/operator_check.py` |
| `docker-compose.nav.yml`, `nav/` | the pc navigator drives the sim: `sim_overlay.yaml` (sim config layer), `nav_config.py` (merges it onto the host config), `nav_check.py` (circle check) |
| `docker-compose.console.yml` | console mode: the real `g1_console.py` + START ALL on the live code; services `live` (setup), `g1`, `console` |
| `g1agent/` | `sim_agent.py` (the robot release's agent in a `sim` mode), `seed_local.py` (both `local.yaml`, sim cert/pin/token, expanded pc copies) |
| `pcshim/` | `sudo` and `docker` stand-ins in the pc image: a row's `sudo docker run/exec` runs its payload in the console container |
| `maps/`, `ros/sim_loop.sh`, `ros/map_selector.py` | extra maps; the sim's map switch (restarts only the sim process) |
| `fetch_live.sh` | each part's `dev` head into `var/live` (`verified`: the verified live set), DA weights, `trav_interfaces` build, `var/g1console/` |
| `ros/mid360.py` | the MID-360 driver (the agent's `lidar` row): the MuJoCo lidar plugin's `/sim/livox/points` -> `/livox/lidar`, with noise and intensity |
| `ros/fastdds.xml` | the sim's Fast DDS profile: 8 MB shared-memory segments, so camera frames skip UDP |
| `test_*.py` | mocked unit tests, run at policy-image build |

## Run

**Maps / reset:** the "Viewer" panel (with `docker-compose.view.yml`) has Reset robot and a
map chooser (wall, maze, rooms; add `maps/<name>.yaml`). See docs/system.md §1.

**System documentation: [docs/system.md](docs/system.md)** (running on another pc, what is
real and what is simulated, sensors including the MID-360 lidar, safety, known limits;
UML in `docs/uml/`).

**Console mode: the real pc console on the real live code** (any pc with docker; the
NVIDIA toolkit for the GPU overlay):

```bash
cd sim/mujoco_g1
C="-f docker-compose.yml -f docker-compose.console.yml -f docker-compose.gpu.yml -f docker-compose.maze.yml -f docker-compose.view.yml"
docker compose $C build           # another country: --build-arg UBUNTU_MIRROR=http://archive.ubuntu.com
GH_TOKEN=<read access to CBG-HUMANOID> docker compose $C run --rm live   # once: code, weights, interfaces
xhost +SI:localuser:$(id -un)                                            # if X refuses
docker compose $C up -d sim policy g1 console panel
```

`g1_console.py` starts as on Thor and runs START ALL: the agent pushes config, loco /
bridge / watchdog start through the robot's agent, and the app, control, movement,
heartbeat and orchestrator rows start their `sudo docker run/exec trav:*` commands. What
is real, what is swapped:

| part | in console mode |
|---|---|
| pc rows | the release's own commands; `pcshim/` runs each payload in the console container (CUDA torch, Depth Anything on the GPU, ~40 ms/frame) instead of a `trav:*` container |
| robot agent | the robot release's `agent/` (TLS WSS 127.0.0.1:8904, token, pin, all routes) in a `sim` mode: no `g1_trav.sh` lifecycle, no cameras/linkd, RF writes, clock set, hands and camera restart answer 409 |
| loco | the live `loco_server.py` (UDP 8899) -> Unitree `LocoClient` -> the sim's `loco` service, DDS domain 0 on `lo` |
| bridge | the sim's T265 model (`ros/t265_odom.py`): `/t265/odom/sample` with scale error and yaw drift |
| lidar | the sim's MID-360 (MuJoCo lidar plugin + `ros/mid360.py`), `/livox/lidar` as the real driver; app Setup -> "livox lidar" plans on it |
| watchdog | the live `agx_watchdog.py`, armed by the heartbeat row |
| config | `var/g1console/{robot,pc}/local.yaml` (`seed_local.py`): every host link 127.0.0.1, a sim-only cert, pin and token; pc copies with `@{key}` paths expanded; `path_manager.yaml` = the release's + `nav/console_overlay.yaml` (A*, legacy recovery) |
| expected failures | `pick_planner` rc 3 (no `trav:curobo`), the head (no servo on this G1), `utlidar`/`slam`/`rf_pub` (not in the sim); `arm` runs (the sim answers `rt/arm_sdk`, `arm_sdk.py`) |

Nothing can reach the lab: every address is loopback and the shim refuses any other
address in a payload. Do not combine with `docker-compose.nav.yml` / `operator.yml`
(their services are the rows).

**The harness and the compose-run stack:**

```bash
cd sim/mujoco_g1
docker compose build
docker compose up --abort-on-container-exit --exit-code-from harness   # exit 0 = PASS
docker compose up sim policy loco monitor                              # just run it
```

**Watch it.** `docker-compose.view.yml` opens the MuJoCo viewer on the host's X display
(`SIM_HEADLESS=false`, X socket and `$XAUTHORITY` mounted read-only):

```bash
docker compose -f docker-compose.yml -f docker-compose.view.yml up   # harness runs; the rest stays up
docker compose down                                                  # close it
```

The robot's geoms are in group 3 so the depth camera does not see them; the viewer draws
groups 0–2 by default, so **press `3` to show the robot**. Without
`docker-compose.gpu.yml` the viewer renders in software (Mesa llvmpipe). Uncapped, llvmpipe's threads starved the stack: in
both runs that showed the robot it fell ~2 s later and the sim once segfaulted (exit -11).
The overlay caps it at `LP_NUM_THREADS=2` (`SIM_GL_THREADS`): with the robot shown the
navigator circle then PASSed (1 run). If the X server refuses the container, run
`xhost +SI:localuser:$(id -un)` once.

Watch the navigator circle:
`docker compose -f docker-compose.yml -f docker-compose.nav.yml -f docker-compose.view.yml up`,
press `3`, and `docker compose ... down` when done.

**The navigator drives it.** `docker-compose.nav.yml` runs awesome-humanoid's pc
navigator against the sim, unchanged, from `${AWESOME_HUMANOID}/pc` mounted read-only:

```bash
docker compose -f docker-compose.yml -f docker-compose.nav.yml build
docker compose -f docker-compose.yml -f docker-compose.nav.yml up --abort-on-container-exit --exit-code-from harness
```

`path_manager.py` plans on the sim camera's cloud (`traversability_source: raw` =
`/depth_anything/points`, its own floor fit, A*), publishes `/cmd_vel` and the real
`/path_manager/status`. `movement_layer.py` forwards `/cmd_vel` over UDP to
`loco_server`, which drives the Unitree policy. The harness becomes `nav/nav_check.py`:
it re-snaps the navigator's origin, sends a circle (radius 1.5 m, 8 waypoints a lap,
2 laps, left of the start, CCW) on `/path_manager/set_waypoints`, and PASSes when the
navigator reports `finished`, the robot turned ≥ 1.8 laps, the pelvis stayed above
0.5 m and `fell_over` stayed ACCEPTED. Results: 4 PASS of 5 runs (1.95–1.96 laps in 52–55 s; one with the viewer). The FAIL was a stale health file, fixed: a restarted (not recreated) policy container kept `/tmp/g1_policy_walking`, so the monitor started on the fallen robot. `policy_node` now deletes it at start.
`NAV_RADIUS` / `NAV_LAPS` change the circle.

**Operate it like the real robot.** `docker-compose.operator.yml` adds the pc navigation
GUI (`maps/metric_map_app.py`) for waypoints and the G1 console (`g1_console.py`) for
MANUAL/AUTO and driving, both on the host's X display, plus `control_layer`, the
manual/auto arbiter:

```bash
C="-f docker-compose.yml -f docker-compose.nav.yml -f docker-compose.operator.yml -f docker-compose.view.yml"
docker compose $C up -d sim policy loco monitor depth nav movement control navgui console panel
docker compose $C --profile check run --rm harness     # scripted check, GUIs not needed
docker compose $C down
```

```
console --UDP 127.0.0.1:8898--> control_layer --/cmd_vel--> movement_layer --UDP--> loco_server
navgui  --/path_manager/set_waypoints--> path_manager --/trav/cmd_vel (AUTO)--> control_layer
```

Draw waypoints on the GUI's map (double-left adds one, index 0 is the locked origin),
then press AUTO in the console; MANUAL and the green stick (or WASD) drive by hand.
`nav/operator_overlay.yaml` puts the host wiring back on top of the sim layer
(`/trav/cmd_vel`, MANUAL on start), and the merged config is written to
`var/operator/path_manager.yaml`, which the GUI's Config button edits.

- **Off the real robot.** `G1_LINK=local` disables the console's robot rows, but
  `g1_ip()` still resolves to the G1's address and the FSM buttons and the GUI's camera
  restart call the robot agent ungated. What stops them: `LOCAL_DIR` is
  `var/operator/`, which holds no agent certificate pin or token, so every agent call
  refuses before connecting ("no agent certificate pin", checked). The containers also
  have no docker, sudo or ssh keys, and the G1's addresses do not route from this PC.
  Do not put a `local.yaml` with the pin into `var/operator/`.
- **Not used here.** The console's own rows (app/control/movement start through
  `sudo docker` with `trav` images this PC does not have; compose runs those parts) and
  START ALL. The GUI's Setup rows: do not start Path planning there (compose's `nav` is
  the navigator; two would fight). Its banner reads NOT ACTIVE because it did not start
  the processes itself.
- **Camera and depth, as on the real robot.** The sim renders a 640x480 RGB camera at the
  real G1 head D435i's hand-eye calibration (config `pick_place.yaml` cameras.g1_head:
  pelvis frame, xyz 0.0397 0.0343 0.4848, rpy -0.11 47.54 1.46 deg; `test_make_scene.py`) on
  `/camera/color/image_raw` + `camera_info`. The `depth` service runs the pc's
  `run_gridmap_and_traversability.py` unchanged (raw mode, remote-camera topic input,
  Depth Anything V2 metric hypersim vits, weights sha256-checked at build) ->
  `/depth_anything/points`, `color_image`, `depth_colormap`: the nav GUI's panels and
  the navigator's cloud. The render's own depth is the D435i's `/camera/aligned_depth_to_color/image_raw` (32FC1 m, no sensor noise): the box pick reads it, navigation does not.
  Measured 2026-12-10, CPU only (no GPU in docker here): camera 2.6 Hz, Depth Anything
  1.3 s a frame (cloud 0.7 Hz) on 4 pinned cores (`DEPTH_CPUS`, `DEPTH_THREADS`); the
  real Thor GPU does ~12 Hz. The GUI's Traversability tab (SAM-TP/GENIE) stays off.
  On CPU the robot fell in AUTO (load 21 on 12 cores, 295 control-loop overruns in 5 min).
- **GPU (`docker-compose.gpu.yml`).** Needs `nvidia-container-toolkit` on the host. Add
  `-f docker-compose.gpu.yml` to every compose command: the sim renders the camera through
  the NVIDIA EGL driver and `depth` runs a CUDA torch build (`TORCH_INDEX=cu126`, image
  `g1-depth-gpu`, 9.4 GB; the pc's script picks cuda by itself). Without the overlay the
  stack stays CPU-only. Measured 2026-12-10 (RTX 3070 Ti, toolkit 1.20.2): camera 7.9 Hz,
  Depth Anything cloud 7.4 Hz, host load 4.6 (CPU-only: 2.6 Hz, 0.7 Hz, load 21).
- **Standing still.** Unitree's policy never stops stepping and its steps wander (5.6 m
  in 3 min at zero command). At zero command `policy_node.PoseHold` steers it back to
  where it stopped: 1.7 cm in 60 s afterwards (heading still drifts ~0.14 rad/min).
  The checkpoint's gait clock never stops, so on its own it **steps in place**. Since
  2026-12-13 `policy_node.StandBalance` makes it stand: at zero command, once the body
  is below 0.1 m/s, the leg targets ramp (0.3 s) from the policy's to the default pose
  plus feedback (ankle pitch on tilt, pitch rate and forward speed, with a 0.15 rad bias;
  hip roll on lateral tilt and speed). A command, or a push (pelvis tilt > 0.3 rad or
  roll/pitch rate > 1.2 rad/s), hands back to the policy within 0.1 s, its gait clock
  restarted; it steps to recover and stands again. The bias is why it holds where the
  2026-12-10 tilt-feedback stand fell: the default pose has the centre of mass ~5 cm
  ahead of the ankles. Freezing / slowing the clock, blending or low-passing the
  policy's targets were all measured worse. Offline (`maze.xml`): 30 s idle roll sd
  < 0.05°, yaw rate < 0.001 rad/s, drift < 1.5 cm; still within 1.2 s after a stop; a
  60 N x 0.2 s push recovers 10/10. Live (with the armature fix below): 10 s idle roll
  sd 0.01°, yaw rate 0.001 rad/s, 1 mm drift. The body velocity is `/odom`'s twist linear
  rotated by yaw: it is world-frame, measured live at 85° yaw.
- **Arm/waist joints buzz (scene bug, found 2026-12-13).** `make_scene.py` gives the
  waist and arms a 200/5 PD and no armature; the wrists (~5e-5 kg m^2) make that PD
  unstable under the Euler integrator, and they chatter at ~85 rad/s RMS at all times.
  It shook the whole body (0.45 rad/s yaw on a standing robot). Fixed: every hinge gets
  armature 0.01 in `build()`, as the legs already had (`test_make_scene.py`).
- **Closer to the real robot (2026-12-13).** Real setup per the user: fixed head D435i,
  no head servo, A* always.
  - *Odometry:* `ros/t265_odom.py` publishes `/t265/odom/sample`, the real T265 topic,
    from the sim's truth with a 1 % distance scale error, a heading random walk
    (0.003 rad/sqrt(s)) and 3 mm noise (`T265_*` env). The navigator reads it unchanged;
    the checks still grade against the true `/odom`.
  - *Navigator config:* `nav/sim_overlay.yaml` keeps only real differences: depth source
    topic, A*/legacy recovery (as the robot runs; the host file says cf_dwa_move/path_seek),
    waypoints from the GUI. Speeds and `grid_max_age_s` are the host's.
  - *Speed:* the pc asks up to 1.2 m/s and 2 rad/s, the console stick up to 3 m/s
    (medium) or 9 m/s (max). The policy was trained to 1 (m/s, rad/s): `policy_node.saturate`
    caps there, as the firmware saturates. Uncapped, 3 m/s from the stick felled it.
    Checked offline: 12/12 upright at the caps.
  - *Depth row:* the app's exact flags, `--head-state-topic /head/state` etc.; with no
    `/head/state` (no servo, as on the robot) the head transform is the identity.
  - *Diagnostics:* the policy logs `[loco] velocity ...` on every command change and
    `[policy] late tick` when a 20 ms step comes >30 ms late (host load; the real
    controller has its own computer).
- **Falls.** After "ready" the policy checks every tick that the robot is upright. If it
  is down it logs `[policy] FELL after N s: xy, z, cmd, held`, resets to `stand` and
  starts fresh (keyframe legs, navigator origin re-snapped), which is what an operator
  lifting the real robot amounts to. Before 2026-12-13 a fallen robot kept getting
  PoseHold commands; the app then showed it ~2.5 m from its start after an idle fall
  whose time and cause were not recorded.
- **Arms.** `policy_node.ARM_POSE` holds them down at the sides as the real G1 walks
  (shoulder pitch 0.3, roll +-0.25, elbow 0.97). At joint 0 the elbows sit at 90 deg with
  the forearms forward. Walks as well: upright 3/3 offline runs of 35 s mixed commands.
- **The real live code (`fetch_live.sh`, `var/live/`).** The containers mount
  awesome-humanoid's robot, pc, config and interfaces (`:ro`) at the head of each part's
  `dev` branch: the code awesome-humanoid dev runs, whose submodules track `dev`. Not the
  umbrella's own submodule pointers: they lag (2026-12-13 they were still at 2026-11-24).
  The commits used are in `var/live/COMMITS`. `./fetch_live.sh` (or the `live` service)
  refreshes them; `LIVE_REF=<branch>` takes another branch's heads, `LIVE_REF=verified` the
  verified live set (config `versions.yaml`: what the deploy last proved on the robot).
  `trav_interfaces` is rebuilt whenever the pc commit changes. Cloned from GitHub into
  `var/live` (gitignored), never the shared `~/awesome-humanoid` checkout, whose branches
  other sessions switch. After a refresh, restart the stack (`up -d --force-recreate`):
  the containers read the code at start. `AWESOME_HUMANOID=<dir>` mounts another checkout.
- **Maze (`maze.yaml`, `docker-compose.maze.yml`).** Add `-f docker-compose.maze.yml` for
  an 8 x 6 m maze of 1 m walls (three 2 m corridors, two U-turns) instead of the single
  wall. Both scenes are built into the image; `G1_URDF` picks one. The navigator is the
  pc's own local vision navigation: path_manager plans on its robot-local window (~4 m)
  rebuilt from the Depth Anything cloud of the plain RGB head camera; it has no global
  map, so give waypoints in line of sight: (5,0) (6,2) (1,2) (0,4) (5,4).
- **Sim restarts.** The sim publishes `/path_manager/reset_odom_origin` 15 s after it
  starts, so a running navigator re-snaps to the robot's new (0,0) instead of steering to
  stale goals (seen: it walked in circles). Torch runs on 1 thread (it took 400% CPU and the
  robot fell on a loaded host).
- **The scripted check drives the robot and replaces the GUI's waypoints.** Run it only
  when nobody is operating.
  (Console mode above runs every row for real; this applies to `docker-compose.operator.yml`.)
  Pressing START ALL or a console row anyway prints these errors, which are expected and harmless:
  `sudo: you do not exist in the passwd database`, `the image trav:curobo is not on this
  machine`, `mkdir: cannot create directory '/awesome-humanoid/pc/local': Read-only file
  system`, and the watchdog's `no agent certificate pin`, which is the safety gate refusing.
  The running stack is unaffected. Why: each row starts the real pc's own containers
  (`sudo docker run ... trav:*`), writes `pc/local`, or needs the G1 agent's certificate.
  In the sim, compose's services already are those processes (`navgui` = app, `nav`,
  `movement`, `control`, `loco`); the console has no sudo, docker or agent, by design.
- **Viewer panel.** `panel` (in `docker-compose.view.yml`, `viewer_panel.py`) opens a small
  "Viewer" window: it shows the robot and fits the camera on start, then **Fit scene**
  (the viewer's Ctrl+A) and **Show/hide robot** (key 3). It presses the viewer's keys
  with xdotool; MuJoCo is unchanged.
- **Closing.** Use `docker compose $C down`, not the windows' close buttons: closing the
  MuJoCo window stops the sim, and `ros2_control_node` segfaults on the way out (seen twice). Restart with the `up -d` line above plus `--force-recreate`: a recreated sim leaves every
  other container in its old IPC namespace (topics visible, no data).
- **Joint states.** `/joint_states` (about 430 Hz) and `/odom` come from the sim:
  `docker exec -it mujoco_g1-sim-1 bash -lc 'source /opt/ros/humble/setup.bash; ros2 topic echo /joint_states --field position'`
  (`ros2 topic hz /joint_states` for the rate). Joint names, positions, velocities and efforts
  are in the order of the message's `name` field.
- **Results.** The scripted check (`nav/operator_check.py`: the console's packets via
  `network_layer.encode_cmd`, the GUI's waypoint message, AUTO, MANUAL) PASSed 1/1:
  2.26 m in MANUAL, both waypoints in 10 s in AUTO, no fall. With the end-point and
  path-length asserts (2026-12-10, GUIs up): PASS 1/1, walked 2.88 m for a 2.5 m route, ended
  0.20 m from the last waypoint. Both windows opened (1 run). Starting
  everything with the viewer at once, the policy once saw the robot fall within 2 s of
  its reset and refused to mark ready; `up -d` again restarted it and it stood.

The config is the host-tuned `config/pc/path_manager.yaml` + its `cfdwa_tuning.yaml`
overlay with `nav/sim_overlay.yaml` on top (merged by `nav/nav_config.py` into
`/tmp`; nothing in awesome-humanoid is edited). The sim layer: raw source, `/odom`,
the `astar` planner and `legacy` recovery (no head servo in the sim: `cf_dwa_move` and
`path_seek` move the head), `/cmd_vel` straight to movement_layer (no `control_layer`
arbiter), 0.5 m/s and 0.8 rad/s caps, AUTOMATIC on start. path_manager logs once that
`trav_interfaces` is missing (the head service client); nothing else uses it here.

Then drive it like the control node would: UDP `struct.pack("<3f", vx, vy, wz)` to
`127.0.0.1:18891`.

- **Monitor image.** `skill-monitor/robot:dev` is not built by this branch: its
  Dockerfile is on `deploy/feat-thor-row` (VERSION 1.0.0, head 1bf77ef; NOT on origin yet, so
  another pc cannot build it until that branch is pushed and tagged v1.0.0). The local image
  carries no revision label; its tree is 1bf77ef's (f847b02 before a rebase). Build it with:
  `git archive deploy/feat-thor-row | docker build -f deploy/Dockerfile.robot -t skill-monitor/robot:dev -`
  (run it in the skillMonitor repo; this recipe was not run here, so the image under test was not overwritten).
  Override the image with `MONITOR_IMAGE`.
- **awesome-humanoid checkout.** Comes from `AWESOME_HUMANOID` (default `~/awesome-humanoid`).
  It is mounted only into `loco`, the robot side. The monitor container gets topics
  only, never the system's code (RESUME.md, session 6 rule).
- **One user and one private IPC namespace for every container.** Containers run as
  `SIM_UID`:`SIM_GID` (default 1000:1000) and share the `sim` container's IPC namespace.
  Fast DDS shared memory does not cross users: a root container discovers the others'
  topics but never receives their data. The namespace is private rather than
  `ipc: host` because, with `ipc: host`, 1 run in 3 hung with no output, with stale
  `fastrtps` segments from killed participants in the host's `/dev/shm`. The suspected
  cause is those segments; it is not proven. As a result, a ROS tool on the host sees the topics but gets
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

The harness also asserts, in step 1, that the depth cloud has no point within 0.5 m of
the lens (the robot is hidden), that the floor is about 1.9 m at the centre, and that
upper rows are farther than lower ones (the image is not flipped). Before the push it
asserts the pelvis is more than 1 m from the wall, so a fall is the push's.

Results on the dev PC (2026-12-09):
- **Repeated runs.** 10/10 PASS on the final stack. Earlier soaks found three flakes,
  each fixed and described below:
  - the monitor started on a fallen robot (health gate);
  - the harness read `/odom` before its first message;
  - a 2.8 m walk ended within 1 m of the old wall at x 4 m (now at x 6 m).
- **Cloud.** Nearest point 1.30–1.33 m, centre 1.73–1.85 m, upper rows about 2.6 m against lower about 1.4 m.
- **Walk.** 2.09–2.32 m in the final soak, 1.81–2.83 m over all soaks. The pelvis is at x ≤ 2.62 at the push; the wall face is at 5.95.
- **Push.** `fell_over` VIOLATED, verdict VIOLATED, intervention ABORT.
- **Build check.** `check_walk.py` stands 10 s and walks 2.20 m in 5 s.
- **Standing drift.** Under ROS control the robot drifts about 0.07 m/s at zero
  command, against about 0.04 m/s stepping MuJoCo directly. Suspected cause: the policy
  reads state over DDS on a wall-clock timer. Not measured.
- **Not ported.** The halt-on-stream-stop check (the robot stops when the UDP stream
  stops) from the earlier host harness.

## Gotchas that shaped the stack

- **Unitree inputs.** `unitree_sdk2py` is not on PyPI, and a pip install from git drops
  its `g1/`, `b2/` and `h1/` (no `__init__.py`). The image uses a pinned checkout on
  `PYTHONPATH`, the commit the dev PC runs.
- **Point-cloud QoS.** The monitor binds `points` with `qos: sensor_data` (best effort), as
  on the robot: it matches a reliable or a best-effort publisher and never backpressures
  perception. (An earlier `depth_image_proc` stage published best-effort to a reliable
  subscription and needed a `topic_tools relay`; the pc's own Depth Anything replaced both.)
- **Startup order.** The sim runs from launch, so the robot has fallen before the policy
  is up. `policy_node` commands the stand pose, calls `reset_world` to the `stand`
  keyframe, and marks itself healthy only after 2 s upright under the policy. `loco` and
  `monitor` wait on that, because otherwise `fell_over` latches at startup. An earlier
  version marked itself healthy at the reset and published nothing before it; 1 run in
  10 then started the monitor on a robot that was down.
- **Wrench body name.** `ExternalWrenchPlugin` reads the body name from
  `wrench.header.frame_id`, and the force is in the body frame.
- **Network.** `archive.ubuntu.com` gives hash mismatches from this network. The image
  uses the `il.` mirror, no by-hash, and retries.

## Known limits

- **`/path_manager/status` is a stand-in in `harness.py`** (walk + push), published as
  `AUTOMATIC` / `following`. It is real under `docker-compose.nav.yml`.
- **The navigator runs without `control_layer`** (manual/auto arbiter, E-STOP) and without
  a head: `cf_dwa_move`, the host's preferred planner, and `path_seek` recovery are not
  exercised. The pc checkout is whatever `${AWESOME_HUMANOID}/pc` holds (here
  `pilot/ansible-deploy` with uncommitted docs changes, at pc 1.0.6 `dev` + those).
- **`/odom` comes from mujoco_ros2_control's free joint.** Its twist linear is in the
  world frame and its angular in the body frame. The real sportmode odom bridge may
  differ. The monitor reads `/t265/odom/sample` (the robot's binding): roll, pitch and z
  pass through from the truth, so `fell_over` sees the true posture; x, y, yaw drift.
- **The depth cloud excludes the robot's own body.** Robot geoms are hidden from the
  camera, so the cloud never contains the robot, which a real head camera can see. Sky
  pixels come back at the far plane.
  The cloud is raw optical points from a camera pitched 40° down, which is what the pc
  publishes at the neutral head pose. The monitor's `real_g1` remap does not undo that
  pitch.
- **`collision_imminent` is not verified.** Measured on the ray-cast version of this
  camera, `collision_risk` fires only within about 0.3 m of the pelvis.
- **Viewer is opt-in.** Headless by default; `docker-compose.view.yml` opens it (see Run).
- **Closer to the real robot (2026-12-13).** Real setup per the user: fixed head D435i,
  no head servo, A* always.
  - *Odometry:* `ros/t265_odom.py` publishes `/t265/odom/sample`, the real T265 topic,
    from the sim's truth with a 1 % distance scale error, a heading random walk
    (0.003 rad/sqrt(s)) and 3 mm noise (`T265_*` env). The navigator reads it unchanged;
    the checks still grade against the true `/odom`.
  - *Navigator config:* `nav/sim_overlay.yaml` keeps only real differences: depth source
    topic, A*/legacy recovery (as the robot runs; the host file says cf_dwa_move/path_seek),
    waypoints from the GUI. Speeds and `grid_max_age_s` are the host's.
  - *Speed:* the pc asks up to 1.2 m/s and 2 rad/s, the console stick up to 3 m/s
    (medium) or 9 m/s (max). The policy was trained to 1 (m/s, rad/s): `policy_node.saturate`
    caps there, as the firmware saturates. Uncapped, 3 m/s from the stick felled it.
    Checked offline: 12/12 upright at the caps.
  - *Depth row:* the app's exact flags, `--head-state-topic /head/state` etc.; with no
    `/head/state` (no servo, as on the robot) the head transform is the identity.
  - *Diagnostics:* the policy logs `[loco] velocity ...` on every command change and
    `[policy] late tick` when a 20 ms step comes >30 ms late (host load; the real
    controller has its own computer).
- **Arms.** Held down at the sides (`policy_node.ARM_POSE`) by stiff position actuators.
- **FSM.** `LocoState` answers `g1_mode.py` (`--status`, `normal`/`run`/`lock`/`damp`/`zero`,
  `--fsm`, `--speed`). Outside 500/801/802 the velocity reads zero, and the policy acts on
  `LocoState.posture()`: lock = stiff stand, damp/zero = the robot sags, back to 500 =
  reset to `stand` (docs/system.md §6). Checked offline: the
  live `g1_mode.py` against `LocoState` on domain 0, `lo`, in a `--network none` container.
- **Not simulated.** The Livox IMU, the vendor `/utlidar` stream, FAST-LIO, `rt/lowstate`,
  hands. (The MID-360 cloud is: the MuJoCo lidar plugin + `ros/mid360.py`.)

## Next

1. Soak the navigator check (5 runs so far) on the GPU overlay; AUTO on the GPU is not tested yet.
2. A `collision_imminent` scenario that walks toward `scene.yaml`'s wall (x 6 m).
3. Livox: `Mujoco3dLidarPlugin` publishes PointCloud2, possibly with config alone
   (untested).

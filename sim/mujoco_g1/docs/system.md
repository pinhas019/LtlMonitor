# The MuJoCo G1 sim: system documentation

A Unitree G1 in MuJoCo, operated by awesome-humanoid's **real pc console and nav app on
the real live code**, entirely in docker. The aim is the smallest sim2real gap: the
release's own code runs unchanged, and only the hardware is simulated.

Diagrams (Mermaid, UML): [components](uml/components.md) ·
[deployment](uml/deployment.md) · [START ALL](uml/start_all.md) ·
[command and sensing paths](uml/paths.md).

## 1. Run it on any pc

You need:
- Linux with X11, docker and docker compose v2.
- For the GPU overlay: an NVIDIA GPU, its driver, and the NVIDIA container toolkit.
  Without it, drop `-f docker-compose.gpu.yml`; Depth Anything then runs on the CPU at
  about 1.3 s per frame, too slow for AUTO.
- A GitHub token with read access to the CBG-HUMANOID repos. Only the setup step uses it.
- About 15 GB of disk for the images, plus 300 MB for `var/live`.

```bash
git clone <skillMonitor> && cd skillMonitor/sim/mujoco_g1
C="-f docker-compose.yml -f docker-compose.console.yml -f docker-compose.gpu.yml -f docker-compose.maze.yml -f docker-compose.view.yml"
docker compose $C build                                   # ~20 min the first time
# outside Israel: docker compose $C build --build-arg UBUNTU_MIRROR=http://archive.ubuntu.com
GH_TOKEN=<token> docker compose $C run --rm live          # once, and to update
xhost +SI:localuser:$(id -un)                             # if X refuses the containers
docker compose $C up -d sim policy g1 console panel       # the console runs START ALL itself
# step by step, with the knobs and troubleshooting: README.md "Quick start on another pc"
docker compose $C down                                    # stop (not the windows' close buttons)
```

The `live` setup step does four things:
1. Clones awesome-humanoid robot, pc, config and interfaces into `var/live/` at the head
   of each part's `dev` branch, the code awesome-humanoid dev runs, and writes the commits
   to `var/live/COMMITS`. `LIVE_REF=<branch>` takes another branch; `LIVE_REF=verified`
   takes the verified live set (config `versions.yaml`) instead. Rerun it and
   `up -d --force-recreate` to move the sim to newer dev code.
2. Downloads the Depth Anything V2 metric weights and checks their sha256.
3. Builds `trav_interfaces` into the pc release, as the deploy's build-artifacts stage does.
4. Creates `var/g1console/`.

`var/` is gitignored, and every file in it is owned by you.

Environment knobs:

| variable | default | what it does |
|---|---|---|
| `SIM_UID` / `SIM_GID` | 1000 | the user the containers run as; set them to `id -u` / `id -g` if you are not 1000 |
| `DISPLAY` | `:1` | your X display (`echo $DISPLAY`) |
| `XAUTHORITY` | `/run/user/1000/gdm/Xauthority` | your X cookie file |
| `ROS_DOMAIN_ID` | 42 | the sim's ROS 2 domain (localhost only) |
| `AWESOME_HUMANOID` | `./var/live` | mount another awesome-humanoid checkout instead |
| `GH_TOKEN`, `LIVE_REF` | — / `dev` | used by setup only |

Restart: `docker compose $C up -d --force-recreate sim policy g1 console panel`. Every
service joins the sim's IPC namespace, so recreating the sim alone leaves the others
seeing topics with no data.

**Maps and reset, from the MuJoCo side.** The "Viewer" panel beside the MuJoCo window has:
- **Reset robot** (`/sim/reset_robot`): back on its feet at the start, policy fresh,
  navigator origin re-snapped.
- **Map + Load map** (`/sim/select_map`; the list comes from the latched `/sim/maps`):
  - **wall:** one wall.
  - **maze:** three corridors, with pillars, crates and a knee-high box.
  - **rooms:** three rooms joined by 1.2 m doorways, with furniture. Route (3,-1) → (5,-1) →
    (7,0) → (7,3) → (5,4).
  - **pick:** a table with the pc's pick box on it (`maps/pick.yaml`): red, 13 x 10 x 17.5 cm,
    0.5 kg, black X marks near the four corners of the face toward the robot. The layout is
    the pc's own twin frames (face 0.38 m ahead, table top 0.77 m). The box is a free body
    (`bodies:` in a map, `make_scene.add_body`); the marks are visual only. Checked offline:
    the pc's `grasp.observe` on the rendered head-camera frame finds it at face x 0.380,
    width 13.2 cm, top 0.152, bottom -0.022 (pelvis frame), the twin's numbers within 3 mm.
    The arm path, checked in an isolated stack (2026-12-14): the release's arm_server took
    the arms (weight 0 -> 1), drove them to the pick's READY_Q within 8 mm and handed them
    back, the robot standing throughout.
    The box carries the handles the pc's planner models along its top (`parts:`, flange_*:
    0.38 m across, 5.5-14 cm behind the face). The map gives the robot the real G1's
    **Inspire hands** (`hands: inspire`, `make_scene.inspire_hands`): the planner's own
    palm / fingers / thumb boxes on each wrist, solid, rubbery (friction 1.2, condim 4).
    Unitree's MJCF has rubber hands that are visual only (contype 0): a palm went through
    the box. The **arms run at arm_server's gains** (kp 60, kd 1.5, every map): the pick's
    touch-to-close reads contact as the arm lagging its command by 8 mm, which stiff arms
    (200/5) never showed. The stand keyframe has the arms down (`ARM_POSE`), so the long
    hands do not hit the table on a reset (it shoved the robot 24 cm back).
    **The whole pick, checked 3/3 in an isolated stack (2026-12-14):** the pc's own
    `BoxPickSkill` (hand_model inspire, CPU planner, the g1_head camera off ROS) with the
    release's arm_server: look -> plan -> take -> approach -> both hands touch (4.4 / 4.5 cm
    into a 4.0 cm close) -> lift -> held; the camera shows the box off the table; the robot
    stands throughout.
    In console mode the pc's `local/pick_place.yaml` is seeded with `camera: g1_head`
    (`nav/console_overlay.yaml`, applied by `g1agent/seed_local.py` to every config file
    whose stem is a key of the overlay); everything else is the release's (hand_model
    inspire, planner curobo, which falls back to the CPU here). `docker-compose.pick.yml`
    starts on the map.
    **Place, checked (2026-12-14):** after a hold, `start("place")` walked the path back:
    `placed`, arms handed back, the box upright on the table. Lift measured with the pc's
    `grasp.observe` on the held frame: the box's bottom rose from -0.022 to +0.049 m (7.1 cm).
    **Limits of the pick in the sim:**
    - Checked at the skill level only (the pc's `BoxPickSkill` + the release's arm_server,
      the orchestrator's carry stream stood in by the probe). Not yet from the app's Pick &
      place tab through the console (FSM check over the agent, the curobo -> CPU fallback,
      the orchestrator's stall_s), nor with the g1 image's sim agent change.
    - The handles are the planner's `flange_*` numbers, not a measurement of the real box.
    - The Inspire hands are the planner's three boxes per hand, fingers open; their mass is
      the rubber hand's. The palms track 1.8 cm above plan at the approach (the pick's sag
      correction meets a lighter hand), and the free-air lag reached 8.1 mm against the 8 mm
      contact threshold in one run: a thin margin.
    - The head camera never sees the robot (group 3): on the robot the hands can hide marks.
    - The arm gains (60/1.5) and the arms-down keyframe apply to every map. A 3-minute blind
      walk on the maze: 1 fall in 2 runs with them (turning beside a wall), 0 in 1 run
      before; late ticks 1 and 0. Too few runs to call it either way.

Loading a map restarts only the sim process inside its container (`ros/sim_loop.sh`,
`ros/map_selector.py`); the container and every other service stay up. The policy resets
whenever the sim restarts: it watches for /clock jumping back, because the latched
/sim/mujoco_model missed one switch. A reset zeroes every joint and base velocity; the
keyframe alone left the ankles spinning at 8–10 rad/s and the robot toppled again. The MID-360 is a plugin inside the sim, so it
always scans the map that is loaded. Closing the MuJoCo window stops the sim
container; MuJoCo then segfaults on its way out, in libGLdispatch, which does no harm.
The policy reads only the newest `/odom` and `/joint_states` (depth 1, best effort: a
reliable depth-1 reader of `/odom` received only 2 Hz). With a deeper
queue, a loaded host left it acting on the fallen state from before the reset: its tilt
feedback kicked the upright robot over, and every reset fell again. After a reset it starts
only once the state reads upright. Its TorchScript net loads once and is warmed up at
start; a fresh net's first calls took 340 ms while the robot fell. Re-falls during the 2 s
stand-up are logged with z, gravity, the worst leg tracking
error and the FSM posture. A map is a `maps/<name>.yaml` (boxes,
cylinders, `yaw_deg`, `floor` colours) and is built into the image.

**Where the viewer and panel run.** Everything runs in docker; only the windows are drawn on the
host's X display (`/tmp/.X11-unix` mounted, `xhost +SI:localuser:<you>`).
- The MuJoCo window is MuJoCo's own `simulate` viewer, started by `mujoco_ros2_control` inside the
  `sim` container (`SIM_HEADLESS=false` in `docker-compose.view.yml`). It shows the one model that
  `ros/sim.launch.py` loaded: `<map>_sim.xml`, the map's scene from `make_scene.py` (G1, floor,
  walls, the MID-360 plugin). Its own File > Load / drag-and-drop is not used: a model loaded
  that way has no ros2_control or sensors attached.
- The "Viewer" panel is a separate Tk app in the `panel` container (`viewer_panel.py`), outside
  MuJoCo. It loads nothing itself: Fit and Show/hide robot press the viewer's keys with
  `xdotool`; Reset robot and Load map are ROS messages to the sim. Load map picks a name from the
  maps baked into the sim image (`/opt/g1/maps.yaml`, built from `maps/*.yaml`), and
  `ros/sim_loop.sh` restarts the sim process on that map's `<map>_sim.xml`.

## 2. What runs, and what is real

| part | where | real (release code, unchanged) | simulated / swapped |
|---|---|---|---|
| physics | `sim` | — | MuJoCo via mujoco_ros2_control (500 Hz), Unitree's G1 MJCF, the maze (`maze.yaml`) |
| locomotion | `policy` | — | Unitree's `motion.pt` RL policy at 50 Hz, standing in for the G1 firmware; it serves the Unitree DDS `loco` API (domain 0, `lo` only) |
| robot agent | `g1` | `robot/agent/` (TLS WSS 127.0.0.1:8904, token, cert pin, routes, Supervisor) | `sim` mode: no `g1_trav.sh` lifecycle, cameras or linkd; RF writes, clock set, hands and camera restart answer 409 |
| loco row | `g1` | `src/loco_server.py` (UDP 8899) → Unitree `LocoClient` | — |
| watchdog row | `g1` | `src/agx_watchdog.py` | — |
| bridge row | `g1` | — | `ros/t265_odom.py`: `/t265/odom/sample` with a 1 % scale error, yaw random walk and noise |
| lidar row | `g1` | — | `ros/mid360.py`: `/livox/lidar`, mounted as on the G1 (§4) |
| console | `console` | `g1_console.py`, START ALL, every row command | `pcshim/`: `sudo` and `docker` stand-ins (§3) |
| app row | `console` | `maps/metric_map_app.py` → gridmap (Depth Anything V2, CUDA) + path_manager (A*) | — |
| control / movement / heartbeat / orchestrator rows | `console` | the release's scripts | — |
| head camera | `sim` | — | MuJoCo CameraPlugin, 640×480 RGB at the D435i's hand-eye calibration (pelvis, pitch 47.54°) |
| arms (`arm` row) | `g1`, `policy` | the release's `arm_server.py`, unchanged (`--iface lo --domain 0`) | `arm_sdk.py` in the policy node answers its `rt/lowstate` (500 Hz: 29 motors in unitree_hg order, waist roll/pitch locked at 0, IMU quaternion and gyro) and takes its `rt/arm_sdk`: the upper-body targets = (1 − w) · the walking side's (`ARM_POSE`, waist 0) + w · arm_sdk's, w = `motor_cmd[29].q`, as the firmware hands over. A command older than 0.5 s counts as w = 0. The commanded kp/kd/tau are not applied: the sim's position actuators keep their own gains |
| config | `g1`, `console` | config 1.0.48 | `local.yaml` on both sides (§5) |

Expected failures, the same as on a real pc or G1 that lacks the hardware:
- `pick_planner`: rc 3, because there is no `trav:curobo` image.
- head: there is no servo; the user's G1 has a fixed D435i.
- `utlidar`, `slam`, `rf_pub`: not in the sim.

## 3. The docker stand-in (`pcshim/`)

Each console row runs `sudo docker run|exec … trav:<image> bash -lc '<payload>'`. In the
console image, `sudo` strips its flags and execs, and `docker` is `pcshim/docker_sim.py`:

- `run -d` starts the payload in a new session and records its state in
  `/tmp/docker-sim/<name>.json`.
- Foreground `run` execs the payload.
- `exec` joins a recorded container's environment and working directory.
- `rm`, `stop`, `inspect` and `ps` act on those records. `image inspect` knows
  `trav:agx`, `trav:latest`, `trav:vtk-tk` and `trav:pick`.
- `compose` (only the head uses it) fails: there is no head servo.

Its guards:
- Only `--network host` is accepted.
- Any non-127.x IPv4 address in a payload is refused.
- The real robot's `RMW_IMPLEMENTATION` and `CYCLONEDDS_URI` are dropped, so the rows
  join the sim's ROS graph.

## 4. Sensors

| sensor | topic | model | from |
|---|---|---|---|
| head RGB (D435i) | `/camera/camera/color/image_raw` | MuJoCo render, 640×480, fovy 55° | `make_scene.py` `CAMERA` |
| head depth (D435i, aligned) | `/camera/aligned_depth_to_color/image_raw` | the same render's depth, 32FC1 m, aligned by construction, no noise or holes (the real one is 16UC1 mm; the pc reads both); the box pick's depth | sim (`plugins.yaml`) |
| depth | `/depth_anything/*` | the release's Depth Anything V2 (metric, ViT-S) on the RGB, as on the robot | app row |
| odometry (T265) | `/t265/odom/sample` | the sim's pelvis pose with scale error, yaw drift and noise | agent `bridge` row |
| MID-360 | `/livox/lidar` | MuJoCo engine plugin: 360 × 56 = 20 160 rays per scan at 10 Hz, FOV 360° × −7…+52°, 0.1–40 m, a regular grid (the real one is a non-repetitive rosette); the row adds 2 cm range noise and intensity | sim (plugin) + agent `lidar` row (driver) |

**MID-360 mount.**
- Unitree's URDF puts `mid360_joint` on `torso_link` at (0.0003, 0, 0.416), and the
  sensor hangs upside-down, tipped 2.3°.
- In the pc's convention that is `lidar_roll_deg` 180 and `lidar_pitch_deg` 2.3, the
  release defaults. So the release reads the sim cloud with no sim overlay.
- Checked with the release's own `lidar_cloud.to_robot`: the floor sits at −1.235 m
  (sensor at 1.253 m), and the south wall at y −0.949 m (its face is at −0.95).

**How it is computed: a MuJoCo plugin.**
- The sim loads `<map>_sim.xml`: the map plus upstream's `mujoco_3d_lidar` engine plugin
  (`mujoco.plugin.lidar`, ros-controls/mujoco_ros2_control tag 0.1.5, not in apt). The
  Dockerfile's `lidarext` stage builds it against the vendored MuJoCo 3.12 and installs it in
  `lib/mujoco_ros2_control/mujoco_plugin/`, the only directory the 0.1.4 node scans.
- The plugin sits on a `mid360` site at the mount above (`make_scene.py` `MID360`). It
  ray-casts inside the physics, off the physics thread (`async`), against every geom group
  except the robot's. The bridge's stock `Mujoco3dLidarPlugin` publishes the raw rays on
  `/sim/livox/points` (`livox_frame`, x y z, NaN = no return).
- The plain `<map>.xml` stays plugin-free: Python's mujoco cannot load a model that names
  an unregistered plugin.
- `ros/mid360.py` (the console's `lidar` row) is the driver on top. It drops no-returns, adds
  2 cm range noise along each ray and an intensity field, and publishes `/livox/lidar`. It
  sends nothing while `/odom` is more than 0.2 s old, i.e. while the sim restarts.
- Checked against the earlier Python ray caster at the same pose: plugin points lie a
  median 1.6 cm from its points (the tail is sparse far floor, grid vs random rays).
- The walls are 1.0 m (maze) and 1.2 m (rooms) and the sensor sits at 1.24 m: it sees the
  floor beyond them, as a real one would.

**DDS: camera frames over shared memory.** The sim runs Fast DDS with an 8 MB shared-memory
segment (`ros/fastdds.xml`). With the default 512 KB, a 921 KB camera frame went over UDP,
and the pc's busy best-effort Depth Anything node received 5 frames in 2 minutes.

**Lidar planning.**
1. In the console, start the `lidar` row (START ALL leaves it off, as on the real pc).
2. In the app's Setup tab, pick the input "livox lidar".
3. The release's `src/lidar/lidar_input.py` then replaces the camera feed, and the A*
   planner plans on the lidar cloud.

Measured: `/livox/lidar` at 10.0 Hz, `lidar_input` 19 ms per scan, and
`/depth_anything/points` at 9.5 Hz. The camera ↔ lidar failover (`skills.enabled`) stays
off, as in the release.

## 5. Config and safety

`g1agent/seed_local.py` writes, once, what `tools/install.sh` writes on the robot and the pc:

**Robot side, `var/g1console/robot/`:**
- `local.yaml` holds the agent token and the ROS and SDK paths of this image.
- `tls/` holds a throwaway self-signed cert.

**Pc side, `var/g1console/pc/`:**
- `local.yaml` holds the same token and the cert's sha256 pin.
- The release's pc files are copied with their `@{key}` paths expanded.
- `path_manager.yaml` = the release's + `nav/console_overlay.yaml` (A*, legacy recovery;
  user 2026-12-13: fixed head D435i, no head servo, always A*).

Seeded files are never overwritten (the host's tuning wins); delete one to re-seed.

**Nothing can reach the lab:**
- Every host link, the `linkswitch` hosts and subnet, the lidar, the hands and the RF
  target are set to 127.0.0.1 on both sides. The list was audited by walking both merged
  configs for any IPv4 outside 127/8, and `test_g1agent.py` asserts it.
- The sim agent refuses to start if a G1 link is not loopback.
- Unitree DDS serves on `lo` only.
- ROS 2 is `ROS_LOCALHOST_ONLY=1` on domain 42.
- The shim refuses non-loopback addresses.

## 6. Behaviour and known limits

**Shaking.** Unitree's `motion.pt` never stops stepping. At zero command the body rocks
±8° in roll and twists at about 1.4 rad/s RMS in yaw. Measured offline over 20 s:

| setup | roll | yaw rate RMS | drift |
|---|---|---|---|
| policy alone | ±8° | 1.37 rad/s | 86 cm |
| policy + PoseHold | ±8° | 1.38 rad/s | 21 cm |
| + StandBalance, arm armature 0.01 (30 s) | sd < 0.05° | < 0.001 rad/s | < 1.5 cm |
| + StandBalance, scene without the armature (30 s) | sd 0.4-0.7° | 0.43-0.56 rad/s | 19-56 cm |
| live, the shipped stack (10 s idle, 2026-12-13) | sd 0.01° | 0.001 rad/s | 0.1 cm |

`StandBalance` (2026-12-13, M7) hands the legs from the policy to a stand with ankle and
hip-roll feedback once the command is zero and the body slow, and back on a command or
a push. The root cause of the shake was a scene bug: the waist/arm joints had no rotor
armature, so the 200/5 PD on the light wrists was unstable under the Euler integrator
and buzzed at ~85 rad/s, shaking the whole robot. `make_scene.py` now gives every hinge
armature 0.01 (as the legs had); `test_make_scene.py` checks it.

PoseHold feeds back toward the pose where the robot stopped; it cuts the walking drift.
`/odom`'s linear twist is world-frame (measured live: at 85° yaw it matched d(position)/dt),
which is what StandBalance's velocity feedback assumes.

**Falls.** After "ready" the policy checks every tick that the robot is upright. On a
fall:
1. It logs `[policy] FELL after N s: xy, z, cmd, held`.
2. It restores the keyframe legs, resets to `stand` and restarts the policy.
3. It re-snaps the navigator's origin (`/path_manager/reset_odom_origin`).

It is the sim's version of an operator lifting the robot. Tested by sidestepping into a
wall at 1 m/s. One idle fall in the console stack (2026-12-13, ~12:30–12:39) happened
before this logging existed, so its cause is not known. Compare the next `FELL` time
with the console's row starts (GPU load when START ALL loads Depth Anything).

**Command smoothing.** Velocity commands are rate-limited (`SIM_ACC_LIN` 1.0 m/s²,
`SIM_ACC_YAW` 2.0 rad/s²; knobs, not measured on the firmware). The planner's step changes
(0 → 0.45 m/s, yaw −0.2 → +1.0 rad/s within 1 s) felled the robot during its first steps.
After any reset the robot takes no command for 2 s while it settles, and a fall during
that time resets again. Only the very first start exits on a fall.

**Release bug found by the sim (pc 1.0.27, `src/lidar/lidar_cloud.py`).**
`Accumulator.add()` keeps a scan whose pose is `None` and clears only when the newest
pose is `None`. If the first scan arrives before the first odometry message, or a scan
lands in an odometry gap over 0.5 s, the next `merged()` raises `TypeError: cannot unpack
non-iterable NoneType` and `lidar_input` dies. The fix belongs in awesome-humanoid-pc: also
clear when the newest pose is valid and an older one is `None`. The sim avoids triggering it: the
MID-360 emulator sends no scans while `/odom` is more than 0.2 s old, so a map switch
leaves a gap with no scans at all. If it dies anyway, re-select "livox lidar" in the
app's Setup tab.

**Command saturation.** The policy was trained on ±1 m/s and ±1 rad/s. Commands are
saturated there, as the firmware saturates. The console stick sends up to 3 m/s
(medium) and 9 m/s (max).

**The FSM.** `LocoState` serves every loco api the live code calls
  (7001-7005 reads, 7101-7105 and 7107 sets), so `g1_mode.py`, which the agent's FSM and
  speed actions run (iface `lo`, domain 0 in console mode), gets the robot's answers. Two of those answers are measured on the robot:
  7102/7103/7104 return 7301 in 500/801, and 7107 needs `_RegistApi`. The values read back
  (`fsm_mode`, `balance_mode`, heights) are not measured (`ponytail:` in the code). Only the
  velocity follows the FSM: it is zero outside 500/801/802, and `policy_node.py` acts on
  `LocoState.posture()`: lock holds the stand pose stiffly (no balance), damp and zero
  track the current joint positions so only damping acts and the robot sags (zero = damp:
  position actuators cannot drop their KD), no fall reset while not walking; back to
  500/801/802 resets to `stand` and starts the policy fresh. Checked live (2026-12-13):
  lock -> damp -> 500 paused, sagged, stood again. The speed mode is stored but has no effect, because the policy saturates at 1 m/s.
  The agent's `fsm_get` reads `speed_mode=` from `--status`, which `g1_mode.py` never prints,
  so it is `None` on the robot too.
  Mapping (`LocoState.posture()`): 500/801/802 walk; 1 damp; 0 zero (= damp); 4 lock, and so are
  2 squat, 3 sit, 200 start and any other id (their motions are not modelled). The arms keep
  their pose in every posture, and standing up from damp/lock is the reset to the `stand`
  keyframe, not a stand-up motion. The path: console -> `lib/g1_mode.py` -> LocoClient -> DDS
  service `loco` (api 7101) -> `LocoState` in the `policy` container -> `policy_node.py` reads
  `posture()` every tick and writes the leg targets.
- E-STOP needs sudo and docker in the `g1` container, which it does not have.

**The lidar sees only the static scene.** Moving objects and the robot's own arms are
not in its rays; the release drops a 0.3 m radius around the robot anyway.

**Image realism (M5).** No textures, noise, blur or exposure on the camera image.

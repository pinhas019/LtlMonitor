# sim/isaac_g1: the MuJoCo G1 stack on Isaac Sim 6.0.1, one apptainer image, streamed over WebRTC

Status (2026-12-29): step one, the G1 with sensors and the stream, is written but not yet run;
see [README.md](README.md). The build and deploy job (`cluster/job.sh`) is
written, tested only with stand-ins. The rest is plan. The image is built only on the cluster. Base: [`../mujoco_g1`](../mujoco_g1/README.md).

## Target (decided 2026-12-28): a cluster RTX 6000 Ada node, apptainer, one SIF for everyone

This replaces the compose overlay and the "Teammate install" section below for this target:
there is no docker on the node. "Replace only the sim" and the ROS contract still hold.

- Run Isaac through the existing `~/isaac/run-isaac.sh`; stream as `stream-isaac.sh` does.
- Each other service is a SIF run with apptainer. `ros_humble-ros-base.sif` is pulled into
  `~/isaac/sif/`. How to build the stack's own images there is not tested yet.
- What compose gave and apptainer does not: a private `/tmp` per run (bind one), a private
  `/dev/shm` (it is the host's), a clean environment (`--cleanenv --no-home`), and
  `depends_on: service_healthy` (the launcher must wait for the policy's ready file).
- The node is reachable only while a Slurm job runs, and `/scratch` is erased at job end.
- G1 console and nav app are Tk windows; WebRTC does not carry them. Undecided.

Open test: ROS data from Isaac to a humble SIF. First attempt (bundled `camera_periodic.py`,
headless, domain 83): no `/rgb` seen after 5 min. The log stops at ROS bridge start-up with the
GPU idle, probably while loading the remote warehouse scene, so ROS itself was not tested.

## Constraints that decide the setup

| constraint | consequence |
|---|---|
| Isaac Sim 6.0.1 minimum: RTX 4080, 16 GB VRAM, driver 595.58.03, 32 GB RAM, 50 GB SSD | The dev PC (RTX 3070 Ti, 8 GB) is below it. Check every teammate PC first |
| One WebRTC client per instance | Teammates do not share a sim; each runs their own |
| The BGU cluster has apptainer, no docker | Same nvcr image works there as a SIF, the compose stack does not |
| WebRTC carries only the Isaac viewport | G1 console, nav app and panel are X11 windows: they need a local (or remote) display |

## Design: replace one service

Only `sim` (MuJoCo) changes. `policy`, `g1`, `console`, `depth`, `nav`, `monitor` run as they are.

```
                 ROS 2 (humble, Fast DDS, domain 42)
  isaac  <---------------------------------------->  policy, g1, console, monitor   (unchanged)
   |  WebRTC 49100/tcp + 47998/udp
   +----> Isaac Sim WebRTC Streaming Client
```

The simulator is the `isaac_g1` package (README.md) and `isaac_g1.def`.

Still to add: it must reproduce this contract.

| direction | name | note |
|---|---|---|
| pub | `/clock`, `/odom`, `/joint_states` | `/odom` twist: linear in world frame, angular in body frame |
| sub | `/position_controller/commands` | 27 position targets, same joint order as `ros/controllers.yaml` |
| pub | `/camera/color/image_raw`, `camera_info` | 640x480, pose and fovy from `make_scene.CAMERA` |
| pub | `/camera/aligned_depth_to_color/image_raw` | 32FC1 metres |
| pub | `/sim/livox/points` (`livox_frame`) | mount from `make_scene.MID360`; `ros/mid360.py` stays the driver |
| pub/sub | `/sim/maps`, `/sim/select_map`, `/sim/mujoco_model` | maps built from the same `maps/*.yaml` boxes and cylinders |
| srv | reset_world, apply_wrench | see the custom-services check below |

T265 odometry (`ros/t265_odom.py`) and Depth Anything need no change. The MuJoCo viewer keys
in `viewer_panel.py` do not apply; Reset robot and Load map (ROS messages) still do.

## Checks before trusting it

- **Shared memory.** Fast DDS SHM needs the same UID and IPC namespace as the other
  containers. The Isaac image defaults to UID 1234; run it as `SIM_UID` and load
  `ros/fastdds.xml`. Running as another UID worked under apptainer, untested under docker.
- **Custom services.** Isaac runs Python 3.12; the humble `mujoco_ros2_control_msgs` build is
  unlikely to import. Use a small humble sidecar or standard-type equivalents.
- **Robot asset.** NVIDIA's `g1.usd` has 43 DOFs. Import the same 29-DOF lock-waist Unitree
  model the MuJoCo sim uses, with the same KP/KD and armature.
- **Real-time factor.** The policy, dead-man and staleness checks run on wall clock: RTF
  about 1 with camera, lidar and stream on is a pass criterion.
- **Physics on CPU** for one robot. A cluster log shows GPU PhysX CUDA error 700 after ~7 h.
- **Lidar.** No Livox profile was found in the image (file-name search); define an RTX lidar
  (360 x 56 rays, -7..+52 deg, 10 Hz, 0.1-40 m), starting from
  `standalone_examples/api/isaacsim.ros2.bridge/rtx_lidar.py`.
- **Stream size** must match the window size, or the log floods with
  "Cannot stream video frame ... exceeds the max" (thousands of lines on the cluster).

## Milestones (riskiest first)

| # | work | passes when |
|---|---|---|
| 1 | Image boots and streams on a teammate-class GPU | WebRTC client shows the viewport |
| 2 | ROS 2 across containers | a humble container receives `/clock` and a 640x480 image |
| 3 | G1 import, unchanged `policy` | stands 10 s, walks >= 1 m in 5 s, RTF >= 0.95 |
| 4 | Camera, depth, lidar | existing harness cloud asserts pass; `/livox/lidar` 10 Hz |
| 5 | Maps, reset, push | `harness.py` exits 0 |
| 6 | Console mode | START ALL, then an A* waypoint run reaches `finished` |

## Teammate install (superseded by the single SIF; kept for the docker route)

1. NVIDIA driver >= 595.58.03, docker, compose v2, NVIDIA container toolkit.
2. GitHub token with read access to the CBG-HUMANOID repos; skillMonitor clone.
3. `docker compose <files> -f docker-compose.isaac.yml build`, then the `live` step and `up`
   as in the MuJoCo README.
4. Open the Isaac Sim WebRTC Streaming Client, connect to the host's IP (127.0.0.1 locally).

Container settings to take from NVIDIA's
[container install page](https://docs.isaacsim.omniverse.nvidia.com/6.0.1/installation/install_container.html)
(re-read it at build time): `--network host`, `ACCEPT_EULA=Y`, cache/log/data volumes,
`ISAACSIM_HOST` for the stream address. It also describes a browser web viewer (not tried).

## What the cluster install already proved

`~/isaac` and `~/isaac-deploy` on cs-6000-04 (RTX 6000 Ada, apptainer): the image boots, the
G1 asset loads (43 DOF), internal humble `rclpy` loads, and a WebRTC client connected. One run
failed to start the stream server (`NVST_R_INTERNAL_ERROR`, cause not checked). Not proven:
ROS data exchange, sensors, walking, docker.

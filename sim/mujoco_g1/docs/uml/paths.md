# Command path and sensing paths

UML sequence diagrams.

## Command: AUTO waypoint to joint targets

```mermaid
sequenceDiagram
  participant G as nav app (GUI)
  participant PM as path_manager (A*)
  participant CL as control_layer
  participant ML as movement_layer
  participant LS as loco_server.py
  participant PO as policy_node
  participant MJ as MuJoCo
  G->>PM: /path_manager/set_waypoints
  loop 20 Hz
    PM->>CL: /trav/cmd_vel (AUTOMATIC)
    CL->>ML: /cmd_vel
    ML->>LS: UDP 8899
    LS->>PO: LocoClient.SetVelocity (DDS, domain 0, lo)
  end
  loop 50 Hz
    PO->>PO: saturate to the trained range, PoseHold at zero command
    PO->>PO: StandBalance: zero command and slow, stand (ankle / hip-roll feedback)
    PO->>MJ: /position_controller/commands
    MJ-->>PO: /odom, /joint_states
  end
```

## Sensing: camera or lidar to the planner

```mermaid
sequenceDiagram
  participant MJ as MuJoCo
  participant CAM as CameraPlugin
  participant DA as gridmap (Depth Anything)
  participant MID as mid360.py
  participant LI as lidar_input.py
  participant T as t265_odom.py
  participant PM as path_manager
  alt app input: camera (default)
    MJ->>CAM: render head camera
    CAM->>DA: /camera/camera/color/image_raw
    DA->>PM: /depth_anything/points
  else app input: livox lidar
    MJ->>MJ: mujoco.plugin.lidar ray-casts the scene (mid360 site)
    MJ-->>MID: /sim/livox/points (raw rays), /odom (freshness)
    MID->>MID: drop no-returns, add noise and intensity
    MID->>LI: /livox/lidar (upside-down sensor frame)
    LI->>PM: /depth_anything/points
  end
  MJ-->>T: /odom
  T->>PM: /t265/odom/sample (with drift)
```

# Components: real release code and sim stand-ins

UML component diagram. Release code runs unchanged; «sim» parts replace hardware.

```mermaid
flowchart TB
  subgraph PC["«container» console (the pc)"]
    CON["«component» g1_console.py<br/>START ALL, rows"]
    SHIM["«sim» pcshim<br/>sudo + docker stand-ins"]
    APP["«component» metric_map_app.py"]
    GRID["«component» gridmap<br/>Depth Anything V2 (CUDA)"]
    LIN["«component» lidar_input.py"]
    PM["«component» path_manager<br/>A*"]
    CTL["«component» control_layer"]
    MOV["«component» movement_layer"]
    HB["«component» heartbeat"]
    ORC["«component» orchestrator"]
  end
  subgraph G1["«container» g1 (the robot)"]
    AG["«component» robot agent<br/>sim mode"]
    LS["«component» loco_server.py"]
    ARM["«component» arm_server.py<br/>arm row (on demand)"]
    WD["«component» agx_watchdog.py"]
    T265["«sim» t265_odom.py<br/>bridge row"]
    MID["«sim» mid360.py<br/>lidar row (driver of the<br/>MuJoCo lidar plugin)"]
  end
  subgraph SIMC["«container» sim + policy"]
    MJ["«sim» MuJoCo<br/>mujoco_ros2_control"]
    CAM["«sim» CameraPlugin<br/>head D435i"]
    POL["«sim» policy_node<br/>motion.pt + loco DDS service<br/>+ rt/arm_sdk, rt/lowstate (arm_sdk.py)"]
  end

  CON -->|"WSS 127.0.0.1:8904<br/>token + cert pin"| AG
  CON -->|"rows: sudo docker run/exec"| SHIM
  SHIM --> APP & CTL & MOV & HB & ORC
  APP --> GRID & PM
  APP -.->|"Setup: livox lidar"| LIN
  AG --> LS & WD & T265 & MID & ARM
  CAM -->|"/camera/.../image_raw"| GRID
  MID -->|"/livox/lidar"| LIN
  GRID -->|"/depth_anything/points"| PM
  LIN -->|"/depth_anything/points"| PM
  T265 -->|"/t265/odom/sample"| PM
  PM -->|"/trav/cmd_vel"| CTL
  CON -->|"UDP 8898 (MANUAL)"| CTL
  CTL -->|"/cmd_vel"| MOV
  MOV -->|"UDP 8899"| LS
  LS -->|"Unitree DDS loco<br/>domain 0, lo"| POL
  ORC -->|"UDP arm port<br/>q14 + weight"| ARM
  ARM <-->|"rt/arm_sdk, rt/lowstate<br/>domain 0, lo"| POL
  CAM -->|"color + aligned depth<br/>(pick, g1_head)"| ORC
  HB -->|"/agx/heartbeat"| WD
  POL -->|"joint targets"| MJ
  MJ -->|"/odom, /joint_states"| POL & T265
  MJ -->|"/sim/livox/points (lidar plugin), /odom"| MID
```

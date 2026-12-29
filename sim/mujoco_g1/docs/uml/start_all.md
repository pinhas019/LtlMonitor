# START ALL in the sim

UML sequence diagram: what happens when `g1_console.py` starts (it runs START ALL itself).

```mermaid
sequenceDiagram
  participant C as g1_console.py
  participant A as robot agent (sim mode)
  participant S as pcshim (sudo/docker)
  participant P as policy (loco DDS)
  C->>A: GET /v1/state (WSS, token, cert pin)
  C->>A: POST /v1/config {system config, digest}
  A-->>C: 200, digest (the same: both local.yaml match)
  C->>A: POST /v1/lifecycle up
  A-->>C: ok, "sim: g1_trav.sh up not run"
  C->>A: POST /v1/services/loco/start
  A->>A: loco_server.py --iface lo --domain 0
  A-->>P: LocoClient over DDS (lo)
  C->>A: start bridge, watchdog
  A->>A: t265_odom.py, agx_watchdog.py
  C->>S: sudo docker run -d trav_app (run_app.sh)
  C->>S: sudo docker exec trav_app metric_map_app.py
  S->>S: app -> gridmap (Depth Anything) + path_manager
  C->>S: control, movement, heartbeat, orchestrator
  C->>S: pick_planner
  S-->>C: rc 3: no trav:curobo (as on a pc without it)
  C->>S: docker compose up head
  S-->>C: refused: no head servo
  Note over C,A: the lidar row is not in START ALL: the operator starts it
```

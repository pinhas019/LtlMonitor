#!/bin/bash
# The sim container's main process. Runs the sim; a map chosen in the viewer panel
# (/sim/select_map -> map_selector.py) restarts only the sim process with that map, so
# this container -- and the IPC namespace every other service joined -- stays up.
# Closing the MuJoCo window still stops the container, as before.
source /opt/ros/humble/setup.bash
mkdir -p /tmp/sim
[ -f /tmp/sim/map ] || echo "${G1_URDF:-/opt/g1/g1.urdf}" > /tmp/sim/map
python3 -u /app/ros/map_selector.py &
while true; do
  rm -f /tmp/sim/switch
  G1_URDF=$(cat /tmp/sim/map) ros2 launch /app/ros/sim.launch.py &
  echo $! > /tmp/sim/launch.pid
  wait $!
  [ -f /tmp/sim/switch ] || exit 0
  echo "[sim] switching to $(cat /tmp/sim/map)"
done

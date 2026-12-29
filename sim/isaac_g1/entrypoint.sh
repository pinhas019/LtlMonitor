#!/bin/bash
# Runs INSIDE the container, from the image or from a bound checkout.
set -euo pipefail
: "${ISAAC_PATH:=/isaac-sim}"
: "${ROS_DISTRO:=humble}"
: "${RMW_IMPLEMENTATION:=rmw_fastrtps_cpp}"
here=$(dirname "$(readlink -f "$0")")
ros_lib="$ISAAC_PATH/exts/isaacsim.ros2.core/$ROS_DISTRO/lib"
export ISAAC_PATH ROS_DISTRO RMW_IMPLEMENTATION
export LD_LIBRARY_PATH="$ros_lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export PYTHONPATH="$(dirname "$here")${PYTHONPATH:+:$PYTHONPATH}"
exec "$ISAAC_PATH/python.sh" -m isaac_g1 "$@"

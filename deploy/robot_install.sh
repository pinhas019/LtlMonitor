#!/usr/bin/env bash
# Build-time install of the robot image (Dockerfile.robot, and hosts that build it from a
# pinned tag of this repo): ROS deps + Spot 2.12.1 from source (C++ ABI vs the ROS packages).
set -euo pipefail
apt-get -o Acquire::http::Pipeline-Depth=0 update   # a proxy on the lab network breaks pipelined index fetches (Hash Sum mismatch)
apt-get install -y wget build-essential python3-dev graphviz \
    ros-humble-sensor-msgs-py ros-humble-rmw-cyclonedds-cpp
cd /tmp
wget http://www.lrde.epita.fr/dload/spot/spot-2.12.1.tar.gz
tar -xzf spot-2.12.1.tar.gz
cd spot-2.12.1
./configure --prefix=/usr --disable-devel
make -j"$(nproc)"
make install
cd /tmp && rm -rf spot-2.12.1*
rm -rf /var/lib/apt/lists/*

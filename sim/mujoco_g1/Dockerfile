# G1 MuJoCo sim, two images from one file (context: this directory):
#   --target sim     mujoco_ros2_control + stock plugins + depth_image_proc (C++, apt)
#   --target policy  Unitree's walking policy + the DDS "loco" service (+ runs the robot's
#                    loco_server.py, mounted read-only from awesome-humanoid)
# Upstream inputs are pinned and checked here, never copied into this repo.
ARG UNITREE_ROS_SHA=d105bfb99549b9fcac80bee979fb5bbefde906f9
ARG RL_GYM_SHA=fb7514ad38fd7d0bb7761beda6c244befa61f9d6
ARG POLICY_SHA256=cf668f75b90d1abf73d2b87612a6e76bccc61ff7e083b63582d3f6aaa3c1759d
# = mujoco_vendor's MuJoCo in ros-humble-mujoco-ros2-control 0.1.4
ARG MUJOCO_VERSION=3.12.0
# unitree_sdk2py 1.0.1 is not on PyPI; this is the commit the dev PC runs.
ARG UNITREE_SDK_SHA=4eadcf6ba0cc822501ff2f1766be637c0fb7f229
# ros-controls/mujoco_ros2_control tag 0.1.5: its mujoco_extensions/mujoco_3d_lidar
ARG MRC_LIDAR_SHA=aadddefd388bf14870a4f50ea07b04d73094b39f

FROM ros:humble AS base
# archive/security.ubuntu.com return "Hash Sum mismatch" from this lab's network, so the
# default is the Israeli mirror; on another pc pass --build-arg UBUNTU_MIRROR=<your
# mirror> (e.g. http://archive.ubuntu.com). Even a mirror flakes mid-sync (index hash
# mismatches): no by-hash, and retry the update.
ARG UBUNTU_MIRROR=http://il.archive.ubuntu.com
RUN sed -i "s#http://archive.ubuntu.com#${UBUNTU_MIRROR}#; s#http://security.ubuntu.com#${UBUNTU_MIRROR}#" /etc/apt/sources.list \
    && echo 'Acquire::By-Hash "no"; Acquire::Retries "5";' > /etc/apt/apt.conf.d/80sim-net \
    && printf '#!/bin/sh\nfor i in 1 2 3 4 5; do apt-get update && exit 0; sleep 10; done; exit 1\n' > /usr/local/bin/apt-update \
    && chmod +x /usr/local/bin/apt-update

FROM base AS assets
ARG UNITREE_ROS_SHA
ARG RL_GYM_SHA
ARG POLICY_SHA256
ARG MUJOCO_VERSION
RUN apt-update && apt-get install -y --no-install-recommends python3-pip curl \
    && rm -rf /var/lib/apt/lists/* && pip3 install --no-cache-dir mujoco==${MUJOCO_VERSION}
RUN git clone --filter=blob:none --no-checkout https://github.com/unitreerobotics/unitree_ros.git /src \
    && cd /src && git sparse-checkout set robots/g1_description && git checkout ${UNITREE_ROS_SHA} \
    && mkdir -p /opt/g1 && cp -r robots/g1_description/meshes /opt/g1/ \
    && cp robots/g1_description/g1_29dof_lock_waist_rev_1_0.xml /opt/g1/g1.xml && rm -rf /src
RUN curl -fsSL -o /opt/g1/motion.pt \
      https://raw.githubusercontent.com/unitreerobotics/unitree_rl_gym/${RL_GYM_SHA}/deploy/pre_train/g1/motion.pt \
    && echo "${POLICY_SHA256}  /opt/g1/motion.pt" | sha256sum -c -
COPY make_scene.py scene.yaml maze.yaml /build/
COPY maps /build/maps
# The maps the viewer panel offers (/opt/g1/maps.yaml: name -> URDF): wall (scene.yaml),
# maze, and every maps/<name>.yaml.
RUN cd /opt/g1 && python3 /build/make_scene.py g1.xml /build/scene.yaml /opt/g1/scene.xml /opt/g1/g1.urdf \
    && python3 /build/make_scene.py g1.xml /build/maze.yaml /opt/g1/maze.xml /opt/g1/maze.urdf \
    && printf 'wall: /opt/g1/g1.urdf\nmaze: /opt/g1/maze.urdf\n' > /opt/g1/maps.yaml \
    && for f in /build/maps/*.yaml; do n=$(basename $f .yaml); \
         python3 /build/make_scene.py g1.xml $f /opt/g1/$n.xml /opt/g1/$n.urdf \
         && echo "$n: /opt/g1/$n.urdf" >> /opt/g1/maps.yaml; done

# The MID-360 as a MuJoCo engine plugin (mujoco.plugin.lidar): upstream's mujoco_3d_lidar,
# not in apt. 0.1.5 = the installed republisher's ray order + geom_group + own-body exclusion.
FROM base AS lidarext
ARG MRC_LIDAR_SHA
RUN apt-update && apt-get install -y --no-install-recommends \
      ros-humble-mujoco-vendor ros-humble-ament-cmake build-essential cmake git \
    && rm -rf /var/lib/apt/lists/*
RUN git init -q /src && cd /src \
    && git fetch -q --depth 1 https://github.com/ros-controls/mujoco_ros2_control ${MRC_LIDAR_SHA} \
    && git checkout -q FETCH_HEAD \
    && . /opt/ros/humble/setup.sh \
    && cmake -S mujoco_extensions/mujoco_3d_lidar -B /build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build /build -j4 \
    && cp "$(find /build -name libmujoco_3d_lidar.so | head -1)" /libmujoco_3d_lidar.so

FROM base AS sim
RUN apt-update && apt-get install -y --no-install-recommends \
      ros-humble-mujoco-ros2-control ros-humble-mujoco-ros2-control-plugins \
      ros-humble-ros2-controllers \
      libegl-mesa0 libgl1-mesa-dri \
    && rm -rf /var/lib/apt/lists/*
COPY --from=assets /opt/g1 /opt/g1
# 0.1.4's ros2_control_node loads engine plugins from <its own dir>/mujoco_plugin (or an
# ament 'mujoco_plugins' index); no MUJOCO_PLUGIN_PATH, not the vendored MuJoCo's dir
COPY --from=lidarext /libmujoco_3d_lidar.so /opt/ros/humble/lib/mujoco_ros2_control/mujoco_plugin/
COPY ros /app/ros
# Headless: the camera plugin renders through EGL: Mesa (CPU), or the NVIDIA driver
# under docker-compose.gpu.yml.
ENV MUJOCO_GL=egl EGL_PLATFORM=surfaceless
CMD ["/app/ros/sim_loop.sh"]

# Viewer panel (Fit / show robot) beside the MuJoCo window; docker-compose.view.yml.
FROM base AS panel
RUN apt-update && apt-get install -y --no-install-recommends python3-tk xdotool \
    && rm -rf /var/lib/apt/lists/*
COPY viewer_panel.py /app/
RUN python3 /app/viewer_panel.py --selftest
CMD ["bash", "-c", "source /opt/ros/humble/setup.bash && exec python3 /app/viewer_panel.py"]

# Libraries only (no sim files): policy and nav build on it; depth builds on navdeps, so a
# scene or code change does not reinstall depth's 3 GB CUDA torch.
FROM base AS pydeps
ARG MUJOCO_VERSION
ARG UNITREE_SDK_SHA
RUN apt-update && apt-get install -y --no-install-recommends python3-pip \
      ros-humble-mujoco-ros2-control-msgs \
    && rm -rf /var/lib/apt/lists/* \
    && pip3 install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.14.1 \
    && pip3 install --no-cache-dir "numpy<2" mujoco==${MUJOCO_VERSION} pytest cyclonedds==0.10.2
# A checkout on PYTHONPATH, not a pip install: its g1/b2/h1 dirs have no __init__.py, so
# setup.py's find_packages drops them and `import unitree_sdk2py` fails.
RUN git clone --filter=blob:none --no-checkout https://github.com/unitreerobotics/unitree_sdk2_python.git /opt/unitree_sdk2_python \
    && git -C /opt/unitree_sdk2_python checkout ${UNITREE_SDK_SHA} && rm -rf /opt/unitree_sdk2_python/.git
ENV PYTHONPATH=/opt/unitree_sdk2_python

FROM pydeps AS policy
COPY --from=assets /opt/g1 /opt/g1
COPY walk_policy.py loco_service.py arm_sdk.py policy_node.py check_walk.py make_scene.py test_*.py /app/
COPY ros /app/ros
WORKDIR /app
# The scene + policy must walk before this image exists.
RUN python3 check_walk.py /opt/g1/scene.xml /opt/g1/motion.pt && python3 -m pytest -q test_*.py ros/test_*.py
CMD ["bash", "-c", "source /opt/ros/humble/setup.bash && exec python3 -u policy_node.py"]

# awesome-humanoid's pc navigator (path_manager + movement_layer), mounted :ro at run time.
FROM pydeps AS navdeps
RUN apt-update && apt-get install -y --no-install-recommends \
      ros-humble-grid-map-msgs python3-scipy python3-opencv \
      python3-tk python3-pil python3-pil.imagetk psmisc \
 && rm -rf /var/lib/apt/lists/*

FROM navdeps AS nav
COPY --from=policy /opt/g1 /opt/g1
COPY --from=policy /app /app
WORKDIR /app
CMD ["bash", "-c", "source /opt/ros/humble/setup.bash && exec python3 -u policy_node.py"]
COPY nav /app/nav
RUN cd /app/nav && python3 -m pytest -q -p no:cacheprovider test_nav_config.py

# The pc's Depth Anything pipeline (run_gridmap_and_traversability.py, mounted :ro at run
# time) on the sim head camera's color, like the real G1 head camera in topic-input mode.
FROM navdeps AS depth
ARG DA_SHA256=b782898d8a3e8be1f639de33837ed85e9b4b73e40f8f5e5cd99067588d722545
# cpu by default; docker-compose.gpu.yml builds cu126 (the script picks cuda when present)
ARG TORCH_INDEX=cpu
RUN pip3 install --no-cache-dir --index-url https://download.pytorch.org/whl/${TORCH_INDEX} "torch==2.14.1+${TORCH_INDEX}" "torchvision==0.29.1+${TORCH_INDEX}" \
 && mkdir -p /opt/models && curl -fsSL -o /opt/models/depth_anything_v2_metric_hypersim_vits.pth \
      https://huggingface.co/depth-anything/Depth-Anything-V2-Metric-Hypersim-Small/resolve/main/depth_anything_v2_metric_hypersim_vits.pth \
 && echo "${DA_SHA256}  /opt/models/depth_anything_v2_metric_hypersim_vits.pth" | sha256sum -c - \
 && python3 -c "import torchvision" \
 && mkdir -p /opt/ros/humble/install \
 && echo 'source /opt/ros/humble/setup.bash' > /opt/ros/humble/install/setup.bash
# ^ the pc's scripts source /opt/ros/humble/install/setup.bash (its images build ROS there;
#   a symlink fails: setup.bash sources setup.sh from its own directory)

# The pc in console mode (docker-compose.console.yml): Depth Anything's CUDA torch + the
# nav dependencies, and `sudo`/`docker` stand-ins (pcshim/) so the console's rows run
# their live payloads here as on the real pc.
FROM depth AS pc
COPY pcshim /opt/pcshim
ENV PATH=/opt/pcshim:$PATH
RUN cd /opt/pcshim && python3 -m pytest -q -p no:cacheprovider test_docker_sim.py && rm -rf __pycache__

# The G1's agent in console mode: the robot release's agent (mounted :ro) in sim mode.
FROM nav AS g1
COPY g1agent /app/g1agent
RUN cd /app/g1agent && python3 -m pytest -q -p no:cacheprovider test_g1agent.py && rm -rf __pycache__

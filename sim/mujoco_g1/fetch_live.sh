#!/bin/bash
# The real live code for the sim: awesome-humanoid's robot/pc/config/interfaces at the
# commits of the verified live set (config versions.yaml), into var/live (gitignored).
# Never the shared ~/awesome-humanoid checkout: other sessions switch its branches.
#   ./fetch_live.sh            the live set named by config's dev branch
#   ./fetch_live.sh <ref>      the live set named by that config ref
set -euo pipefail
cd "$(dirname "$0")"
# the private repos: GH_TOKEN (any pc, e.g. inside the `live` container) or the gh login
if [ -n "${GH_TOKEN:-}" ]; then
  HELPER='!f() { echo username=x-access-token; echo "password=$GH_TOKEN"; }; f'
else
  HELPER='!gh auth git-credential'
fi
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0="$HELPER"
URL=https://github.com/CBG-HUMANOID/awesome-humanoid
mkdir -p var/live && cd var/live
[ -d config ] || git clone -q --filter=blob:none --no-checkout "$URL-config.git" config
git -C config fetch -q origin
SET=$(git -C config show "origin/${1:-dev}:versions.yaml")
for part in robot pc config interfaces; do
  commit=$(echo "$SET" | sed -n "s/^$part: *{.*commit: *\([0-9a-f]\{40\}\).*/\1/p")
  [ -n "$commit" ] || { echo "no $part commit in versions.yaml" >&2; exit 1; }
  [ -d $part ] || git clone -q --filter=blob:none --no-checkout "$URL-$part.git" $part
  git -C $part fetch -q origin "$commit" 2>/dev/null || git -C $part fetch -q origin
  git -C $part checkout -q "$commit"
  echo "$part $(git -C $part log --oneline -1 | cut -c1-70)"
done
# What a pc install adds beside the release: its local/ (mounted over by the console's
# writable dir) and Depth Anything's weights (not in git; the app's gridmap row loads
# them from @{container.trav.depth_anything} = <pc>/Depth-Anything-V2/checkpoints).
mkdir -p pc/local pc/Depth-Anything-V2/checkpoints
W=pc/Depth-Anything-V2/checkpoints/depth_anything_v2_metric_hypersim_vits.pth
DA_SHA256=b782898d8a3e8be1f639de33837ed85e9b4b73e40f8f5e5cd99067588d722545
if ! echo "$DA_SHA256  $W" | sha256sum -c - >/dev/null 2>&1; then
  curl -fsSL -o "$W" https://huggingface.co/depth-anything/Depth-Anything-V2-Metric-Hypersim-Small/resolve/main/depth_anything_v2_metric_hypersim_vits.pth
  echo "$DA_SHA256  $W" | sha256sum -c -
fi
# The release's built tree (the deploy's build-artifacts stage; pc/docker/head-nav/
# build_interfaces.sh): trav_interfaces, which the app's planner and head adapter import.
# A plain Humble image (the `live` service: the sim's); its setuptools must match its packaging.
if ! ls pc/src/trav_interfaces/install/trav_interfaces/local/lib/python3*/dist-packages/trav_interfaces/srv/__init__.py \
     >/dev/null 2>&1; then
  command -v colcon >/dev/null || { echo "no colcon: run me in the live service" >&2; exit 1; }
  (cd pc/src/trav_interfaces && set +u && source /opt/ros/humble/setup.bash && rm -rf build install log \
     && colcon build --packages-select trav_interfaces --install-base install --build-base build \
          --event-handlers console_cohesion- >/tmp/trav_interfaces_build.log 2>&1) \
    || { tail -20 /tmp/trav_interfaces_build.log >&2; exit 1; }
  echo "trav_interfaces built"
fi
# The console mode's writable dirs: yours, made before compose would make them as root.
mkdir -p ../g1console/robot ../g1console/pc

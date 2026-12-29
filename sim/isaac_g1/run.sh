#!/bin/bash
# Runs on the HOST: this checkout's code inside the Isaac Sim image.
#   run.sh [--set robot=...] [--check DIR]
#
#   ISAAC_ROOT   caches and logs            (default ~/isaac)
#   ISAAC_SIF    the image                  (default $ISAAC_ROOT/sif/isaac-sim_6.0.1.sif)
#   ISAAC_BINDS  more binds, src:dst,...    (default none)
set -euo pipefail
: "${ISAAC_ROOT:=$HOME/isaac}"
: "${ISAAC_SIF:=$ISAAC_ROOT/sif/isaac-sim_6.0.1.sif}"
: "${ISAAC_PATH:=/isaac-sim}"
: "${ISAAC_BINDS:=}"
sim_dir=$(dirname "$(dirname "$(readlink -f "$0")")")   # holds isaac_g1/ and mujoco_g1/maps
[ -f "$ISAAC_SIF" ] || { echo "no image at $ISAAC_SIF; set ISAAC_SIF" >&2; exit 1; }
nvidia-smi -L >/dev/null || { echo "no GPU here" >&2; exit 1; }
mkdir -p "$ISAAC_ROOT"/{cache/kit,kit-data,kit-logs}

# Without a writable kit/cache the RTX renderer fails, and only logs a warning.
exec apptainer exec --nv \
    --bind "$ISAAC_ROOT/cache/kit:$ISAAC_PATH/kit/cache" \
    --bind "$ISAAC_ROOT/kit-data:$ISAAC_PATH/kit/data" \
    --bind "$ISAAC_ROOT/kit-logs:$ISAAC_PATH/kit/logs" \
    --bind "$sim_dir:/opt/sim:ro" ${ISAAC_BINDS:+--bind "$ISAAC_BINDS"} \
    --env "ISAAC_PATH=$ISAAC_PATH,ACCEPT_EULA=Y,PRIVACY_CONSENT=Y,OMNI_KIT_ACCEPT_EULA=YES" \
    "$ISAAC_SIF" /bin/bash /opt/sim/isaac_g1/entrypoint.sh "$@"

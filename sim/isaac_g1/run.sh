#!/bin/bash
# Runs on the HOST: the G1 app in Isaac Sim.
#   run.sh [--set robot=...] [--check DIR]
#
#   G1_SIF       the built image: run the code inside it
#   (unset)      run this checkout's code in the stock Isaac image, ISAAC_SIF
#   ISAAC_ROOT   caches and logs            (default ~/isaac)
#   ISAAC_SIF    the stock image            (default $ISAAC_ROOT/sif/isaac-sim_6.0.1.sif)
#   ISAAC_BINDS  more binds, src:dst,...    (default none)
set -euo pipefail
: "${ISAAC_ROOT:=$HOME/isaac}"
: "${ISAAC_SIF:=$ISAAC_ROOT/sif/isaac-sim_6.0.1.sif}"
: "${ISAAC_PATH:=/isaac-sim}"
: "${ISAAC_BINDS:=}"
: "${G1_SIF:=}"
image=${G1_SIF:-$ISAAC_SIF}
[ -f "$image" ] || { echo "no image at $image; set G1_SIF or ISAAC_SIF" >&2; exit 1; }
nvidia-smi -L >/dev/null || { echo "no GPU here" >&2; exit 1; }
mkdir -p "$ISAAC_ROOT"/{cache/kit,kit-data,kit-logs}

# Without a writable kit/cache the RTX renderer fails, and only logs a warning.
opts=(--nv
    --bind "$ISAAC_ROOT/cache/kit:$ISAAC_PATH/kit/cache"
    --bind "$ISAAC_ROOT/kit-data:$ISAAC_PATH/kit/data"
    --bind "$ISAAC_ROOT/kit-logs:$ISAAC_PATH/kit/logs"
    --env "ISAAC_PATH=$ISAAC_PATH,ACCEPT_EULA=Y,PRIVACY_CONSENT=Y,OMNI_KIT_ACCEPT_EULA=YES")
[ -z "$ISAAC_BINDS" ] || opts+=(--bind "$ISAAC_BINDS")

if [ -n "$G1_SIF" ]; then
    exec apptainer run "${opts[@]}" "$G1_SIF" "$@"
fi
sim_dir=$(dirname "$(dirname "$(readlink -f "$0")")")   # holds isaac_g1/ and mujoco_g1/maps
exec apptainer exec "${opts[@]}" --bind "$sim_dir:/opt/sim:ro" \
    "$ISAAC_SIF" /bin/bash /opt/sim/isaac_g1/entrypoint.sh "$@"

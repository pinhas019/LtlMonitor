#!/bin/bash
#SBATCH --job-name=isaac-g1
#SBATCH --partition=rtx6000
#SBATCH --gres=gpu:rtx_6000:1
#SBATCH --cpus-per-task=8
#SBATCH --mem=64G
#SBATCH --time=05:00:00
#SBATCH --output=isaac-g1-%j.log
#
# Submit from the repo root on the login node. Steps run in order; the first failure ends the job.
#   sbatch sim/isaac_g1/cluster/job.sh                 all four steps
#   sbatch sim/isaac_g1/cluster/job.sh check           just one, or any list
#
#   check        this checkout in the stock Isaac image: does every sensor return data?
#   build        make the image; the previous one is kept as <image>.prev
#   check-image  the same check, on the built image
#   stream       stream the built image until the job's time limit
#
# ISAAC_ROOT, ISAAC_SIF as in run.sh; G1_IMAGE is where the image goes. Options for sbatch
# itself (another partition, less time) go before the script name and win over the lines above.
set -euo pipefail
: "${ISAAC_ROOT:=$HOME/isaac}"
: "${ISAAC_SIF:=$ISAAC_ROOT/sif/isaac-sim_6.0.1.sif}"
: "${G1_IMAGE:=$ISAAC_ROOT/sif/g1-isaac.sif}"
: "${SCRATCH_ROOT:=/scratch/$USER}"
: "${CHECK_TIMEOUT:=20m}"
export ISAAC_ROOT ISAAC_SIF
unset G1_SIF
# Slurm runs a copy of this file, so the checkout is found from the submit folder.
sim=${SLURM_SUBMIT_DIR:-$PWD}/sim
[ -f "$sim/isaac_g1/run.sh" ] || { echo "submit from the repo root" >&2; exit 1; }
[ $# -gt 0 ] || set -- check build check-image stream
job=${SLURM_JOB_ID:-manual}

check() {  # check <name>: Kit's exit code says nothing, result.json does
    local out=$ISAAC_ROOT/checks/$job/$1
    mkdir -p "$out"
    rm -f "$out/result.json"
    ISAAC_BINDS="$out" timeout "$CHECK_TIMEOUT" "$sim/isaac_g1/run.sh" --check "$out" || true
    grep -q '^  "ok": true' "$out/result.json" || { echo "FAILED: see $out" >&2; return 1; }
    echo "passed: $out"
}

build() {
    local tmp=$SCRATCH_ROOT/isaac-g1-$job
    mkdir -p "$tmp"
    trap "rm -rf '$tmp'" EXIT
    export APPTAINER_TMPDIR=$tmp APPTAINER_CACHEDIR=$tmp/cache
    (cd "$sim" && apptainer build --fakeroot --build-arg BASE_SIF="$ISAAC_SIF" \
        "$tmp/g1.sif" isaac_g1/isaac_g1.def)
    cp "$tmp/g1.sif" "$G1_IMAGE.new"
    [ ! -f "$G1_IMAGE" ] || mv -f "$G1_IMAGE" "$G1_IMAGE.prev"
    mv "$G1_IMAGE.new" "$G1_IMAGE"
    rm -rf "$tmp"
    (cd "$(dirname "$G1_IMAGE")" && sha256sum "$(basename "$G1_IMAGE")" | tee "$G1_IMAGE.sha256")
}

for step in "$@"; do
    case $step in check | build | check-image | stream) ;; *) echo "unknown step: $step" >&2; exit 2 ;; esac
done
echo "commit $(git -C "$sim" rev-parse --short HEAD 2>/dev/null || echo unknown) on $(hostname), steps: $*"
for step in "$@"; do
    echo "== $step $(date +%T)"
    case $step in
        check) check checkout ;;
        build) build ;;
        check-image) G1_SIF=$G1_IMAGE check image ;;
        stream) G1_SIF=$G1_IMAGE "$sim/isaac_g1/run.sh" ;;
    esac
done

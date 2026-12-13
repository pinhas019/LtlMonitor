#!/bin/bash
# The real live code for the sim: awesome-humanoid's robot/pc/config/interfaces at the
# commits of the verified live set (config versions.yaml), into var/live (gitignored).
# Never the shared ~/awesome-humanoid checkout: other sessions switch its branches.
#   ./fetch_live.sh            the live set named by config's dev branch
#   ./fetch_live.sh <ref>      the live set named by that config ref
set -euo pipefail
cd "$(dirname "$0")"
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0='!gh auth git-credential'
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

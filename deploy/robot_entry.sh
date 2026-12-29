#!/usr/bin/env bash
# The robot tier in ONE container: clock + evaluator + monitor (passive), plus the skills
# node when the config asks for it, for hosts that
# run one container per component instead of docker-compose.robot.yml.
#
# Its whole input is ONE host config (skill_monitor/host_config.py; the contract is
# skill_monitor/interface/inputs.yaml): the adapter profile, the spec, the tick rate and
# the host's topics bound to the profile's input slots. Its outputs are the contract's
# topics (interface/outputs.yaml) plus the verdict records under OUTPUT_DIR.
#
#   MONITOR_CONFIG  the host config        (default /etc/skill_monitor/host.yaml)
#   OUTPUT_DIR      verdict records        (default /data/output)
#
# A config that does not validate stops here, before any node starts. The first process
# to exit stops the container, so whoever runs it sees one failure. No supervisor: a
# zero Twist on /cmd_vel is not a stop where another node streams /cmd_vel.
# ponytail: one container for 4 processes, one each if one needs its own restart.
set -eo pipefail
source /opt/ros/humble/setup.bash   # before -u: setup.bash reads unset variables
set -u
export PYTHONPATH=/app:/usr/lib/python3.10/site-packages:${PYTHONPATH:-}

CFG="${MONITOR_CONFIG:-/etc/skill_monitor/host.yaml}"
ARGS="$(python3 -m skill_monitor.host_config args "$CFG")"   # validates; set -e stops on a bad one
mapfile -t A <<< "$ARGS"                                   # adapter, spec, tick_hz, skills|-

python3 -m skill_monitor.backend.clock_node --rate "${A[2]}" --source wall --no-http &
python3 -m skill_monitor.backend.evaluator_node --host-config "$CFG" &
python3 -m skill_monitor.backend.monitor_node --formulas-file "${A[1]}" \
    --passive --output-dir "${OUTPUT_DIR:-/data/output}" &
if [ "${A[3]}" = skills ]; then                            # the config has a `skills` section
    python3 -m skill_monitor.backend.skills_node --host-config "$CFG" &
fi

trap 'kill $(jobs -p) 2>/dev/null' EXIT
wait -n

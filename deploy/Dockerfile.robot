# The whole robot tier (clock + evaluator + monitor) in one image, for hosts that run one
# container per component. Same content as Dockerfile.monitor + Dockerfile.evaluator, plus
# CycloneDDS; builds on x86_64 and aarch64, also straight from a release tag:
#   docker build -f deploy/Dockerfile.robot https://github.com/pinhas019/LtlMonitor.git#v<VERSION>
# Input: one host config at MONITOR_CONFIG (README "Integrating a host").
FROM ros:humble

WORKDIR /app

COPY deploy/robot_install.sh /usr/local/bin/
RUN robot_install.sh

COPY deploy/robot_entry.sh /usr/local/bin/
COPY skill_monitor/ ./skill_monitor/
COPY pyproject.toml VERSION ./

ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app SKILL_MONITOR_CONFIG=/config
VOLUME ["/config", "/data"]

ENTRYPOINT ["/usr/local/bin/robot_entry.sh"]

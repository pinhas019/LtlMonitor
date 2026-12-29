#!/usr/bin/env bash
# llama-server from one flat YAML file: every `key: value` line is its flag `--key value`, and
# `key: true` the bare `--key`. llama-server itself refuses a flag it does not know.
#
#   LLM_CONFIG  the config        (default /etc/skill_monitor/llm.yaml)
set -euo pipefail

CFG="${LLM_CONFIG:-/etc/skill_monitor/llm.yaml}"
[ -r "$CFG" ] || { echo "llm: no config at $CFG" >&2; exit 1; }

FLAGS=()
while IFS= read -r line || [ -n "$line" ]; do
    [[ "$line" =~ ^[[:space:]]*(#.*)?$ ]] && continue
    [[ "$line" =~ ^([a-z][a-z0-9-]*):[[:space:]]+(.*[^[:space:]])[[:space:]]*$ ]] ||
        { echo "llm: $CFG: not a flat 'key: value' line: $line" >&2; exit 1; }
    key="${BASH_REMATCH[1]}" value="${BASH_REMATCH[2]}"
    if [[ "$value" =~ ^\"([^\"]*)\"([[:space:]]+#.*)?$ || "$value" =~ ^\'([^\']*)\'([[:space:]]+#.*)?$ ]]; then
        value="${BASH_REMATCH[1]}"
    else
        value="${value%%[[:space:]]#*}"
        value="${value%"${value##*[![:space:]]}"}"
    fi
    FLAGS+=("--$key")
    [ "$value" = true ] || FLAGS+=("$value")
done < "$CFG"

exec "${LLAMA_SERVER:-/app/llama-server}" "${FLAGS[@]}"

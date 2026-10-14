#!/bin/bash
set -euo pipefail
cd /opt/fleaflea-perf
name=${1:?run name}; pairs=${2:-10}; seconds=${3:-45}; mode=${4:-relay}
mkdir -p results/chat187
if ! mkdir "results/chat187/$name.lock"; then exit 2; fi
mpstat -P ALL 1 >"results/chat187/$name-runner-cpu.txt" &
cpu_pid=$!
trap 'kill "$cpu_pid" 2>/dev/null || true' EXIT
set +e
sudo docker run --rm --name "chat187-$name" --network host --user "$(id -u):$(id -g)" \
 -v /opt/fleaflea-perf/chat187:/scripts:ro -v /opt/fleaflea-perf/results/chat187:/results \
 -v /etc/ssl/certs/ca-certificates.crt:/etc/ssl/certs/ca-certificates.crt:ro \
 -e BASE_URL=https://10.20.0.2 -e DATA_FILE=/scripts/chat-data.json \
 -e "PAIRS=$pairs" -e "RUN_SECONDS=$seconds" -e "MODE=$mode" -e "RUN_ID=$name" \
 -e "SUMMARY_PATH=/results/$name.json" \
 grafana/k6@sha256:e66db15b860113878fa74670e31f5e274830b7b6e42c8bff28b2f2d86a257603 \
 run --out "json=/results/$name-raw.jsonl" /scripts/chat-relay.js >"results/chat187/$name.log" 2>&1
code=$?
set -e
printf '%s\n' "$code" >"results/chat187/$name.exit"
tail -n 12 "results/chat187/$name.log"
printf 'RUN=%s EXIT=%s\n' "$name" "$code"

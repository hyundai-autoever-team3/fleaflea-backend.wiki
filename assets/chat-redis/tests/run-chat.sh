#!/usr/bin/env bash
set -euo pipefail
cd /opt/fleaflea-perf
name="${1:?run name}"
pairs="${2:-10}"
seconds="${3:-45}"
mode="${4:-relay}"
expected="${5:-true}"
same_node="${6:-false}"
sender_node="${7:-node-a}"
mkdir -p results/chat
if ! mkdir "results/chat/$name.lock" 2>/dev/null; then
  echo "CHAT_RUN_ALREADY_STARTED=$name"
  exit 0
fi
mpstat -P ALL 1 >"results/chat/$name-runner-cpu.txt" &
cpu_pid=$!
trap 'kill "$cpu_pid" 2>/dev/null || true' EXIT
set +e
sudo docker run --rm --network host --user "$(id -u):$(id -g)" \
  -v /opt/fleaflea-perf:/scripts:ro -v /opt/fleaflea-perf/results/chat:/results \
  -v /etc/ssl/certs/ca-certificates.crt:/etc/ssl/certs/ca-certificates.crt:ro \
  -e BASE_URL=https://10.20.0.2 -e DATA_FILE=/scripts/chat-data.json \
  -e "PAIRS=$pairs" -e "RUN_SECONDS=$seconds" -e "MODE=$mode" -e "EXPECT_RELAY=$expected" \
  -e "SAME_NODE=$same_node" -e "SENDER_NODE=$sender_node" -e "RUN_ID=$name" -e "SUMMARY_PATH=/results/$name.json" \
  -e K6_WEB_DASHBOARD=true -e K6_WEB_DASHBOARD_PORT=-1 -e K6_WEB_DASHBOARD_PERIOD=2s \
  -e "K6_WEB_DASHBOARD_EXPORT=/results/$name.html" \
  grafana/k6@sha256:e66db15b860113878fa74670e31f5e274830b7b6e42c8bff28b2f2d86a257603 run /scripts/chat-relay.js \
  >"results/chat/$name.log" 2>&1
code=$?
set -e
tail -n 14 "results/chat/$name.log"
printf 'CHAT_TEST_EXIT=%s RESULT=%s\n' "$code" "$name"
printf '%s\n' "$code" >"results/chat/$name.exit"
# Preserve failed measurements and prevent the SSH transport helper from rerunning a workload.
exit 0

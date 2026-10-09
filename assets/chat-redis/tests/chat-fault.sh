#!/usr/bin/env bash
set -euo pipefail
cd /opt/fleaflea-perf
echo "FAULT_SCHEDULED $(date -Is)"
sleep 12
echo "REDIS_STOP $(date -Is)"
sudo docker compose stop redis
sleep 12
echo "REDIS_START $(date -Is)"
sudo docker compose up -d redis
echo "FAULT_FINISHED $(date -Is)"

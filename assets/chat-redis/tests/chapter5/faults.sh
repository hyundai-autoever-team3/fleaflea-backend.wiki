#!/bin/bash
set -euo pipefail
cd /opt/fleaflea-perf
kind=${1:?redis or app}
log="results/chat187-server/$kind-faults.log"
exec >>"$log" 2>&1
printf 'START %s %s\n' "$kind" "$(date -Is)"
sleep 45
for cycle in 1 2 3; do
  printf 'STOP %s %s %s\n' "$kind" "$cycle" "$(date -Is)"
  if [ "$kind" = redis ]; then
    sudo docker compose -f compose.yml -f chat187/compose.yml stop redis
  else
    sudo docker cp fleaflea-gcp-perf-app-replica-1:/tmp/chat187-gc.log "results/chat187-server/app-b-before-cycle-$cycle-gc.log" || true
    sudo docker compose -f compose.yml -f chat187/compose.yml stop -t 10 app-replica
  fi
  sleep 10
  printf 'START_RECOVERY %s %s %s\n' "$kind" "$cycle" "$(date -Is)"
  if [ "$kind" = redis ]; then
    sudo docker compose -f compose.yml -f chat187/compose.yml up -d --no-deps redis
  else
    sudo docker compose -f compose.yml -f chat187/compose.yml up -d --no-deps --force-recreate app-replica
  fi
  ready=false
  for attempt in $(seq 1 60); do
    if [ "$kind" = redis ]; then
      if sudo docker exec fleaflea-gcp-perf-redis-1 sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli PING' | grep -q PONG; then ready=true; break; fi
    else
      if curl -fsS --max-time 2 http://127.0.0.1:8082/readyz >/dev/null; then ready=true; break; fi
    fi
    sleep 2
  done
  printf 'RECOVERED %s %s %s ready=%s\n' "$kind" "$cycle" "$(date -Is)" "$ready"
  if [ "$ready" != true ]; then exit 1; fi
  sleep 35
done
printf 'FINISHED %s %s\n' "$kind" "$(date -Is)"

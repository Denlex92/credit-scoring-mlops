#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
# Prefer a native Unix socket. Use the existing local WSL endpoint only when needed.
for attempt in {1..18}; do
  if timeout 4 docker version --format '{{.Server.Version}}' >/dev/null 2>&1; then
    break
  elif timeout 3 docker -H tcp://127.0.0.1:2375 version --format '{{.Server.Version}}' >/dev/null 2>&1; then
    export DOCKER_HOST=tcp://127.0.0.1:2375
    break
  fi
  sleep 2
done
timeout 5 docker version --format '{{.Server.Version}}' || { echo "Docker Engine unavailable in Ubuntu."; exit 1; }
if [[ -x /usr/libexec/docker/cli-plugins/docker-compose ]]; then
  export DOCKER_CONFIG="$(mktemp -d)"
  trap 'rm -rf -- "$DOCKER_CONFIG"' EXIT
  mkdir -p "$DOCKER_CONFIG/cli-plugins"
  for p in docker-buildx docker-compose; do
    ln -s "/usr/libexec/docker/cli-plugins/$p" "$DOCKER_CONFIG/cli-plugins/$p"
  done
fi
case "${1:-start}" in
  start) docker compose -p creditpj up -d --wait --wait-timeout 120; bash deploy/smoke.sh http://127.0.0.1:8080 ;;
  stop) docker compose -p creditpj stop ;;
  rebuild) docker compose -p creditpj build; docker compose -p creditpj up -d --wait; bash deploy/smoke.sh http://127.0.0.1:8080 ;;
  *) echo "Expected start, stop or rebuild"; exit 2 ;;
esac

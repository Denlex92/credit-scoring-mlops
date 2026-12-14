#!/usr/bin/env bash
# No network or cluster. Simulate an existing release and an unhealthy endpoint.
set -euo pipefail
export SCORING_HOST=credit.example.test
export BACKEND_IMAGE="ghcr.io/demo/backend@sha256:$(printf 'a%.0s' {1..64})"
export FRONTEND_IMAGE="ghcr.io/demo/frontend@sha256:$(printf 'b%.0s' {1..64})"
export SCORING_EXPERIMENT_KEY=simulation KUBECONFIG_B64=ZGVtbw==
export EVENTS="$(mktemp)"
trap 'rm -f -- "$EVENTS"' EXIT
kubectl() {
  echo "$*" >> "$EVENTS"
  case "$*" in
    *"get deployment backend"*) echo 17 ;;
    *"get deployment frontend"*) echo 9 ;;
    *"apply "*) cat >/dev/null ;;
    "kustomize "*) echo "mock" ;;
  esac
}
curl() { return 22; }
export -f kubectl curl
if bash deploy/release.sh staging; then
  echo "Expected failed smoke check" >&2
  exit 1
fi
grep -Fq 'rollout undo deployment/backend --to-revision=17' "$EVENTS"
grep -Fq 'rollout undo deployment/frontend --to-revision=9' "$EVENTS"
echo "Rollback simulation passed"

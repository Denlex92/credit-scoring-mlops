#!/usr/bin/env bash
set -euo pipefail

environment="${1:?expected staging or production}"
[[ "$environment" == staging || "$environment" == production ]] || exit 2
namespace="credit-$environment"
: "${SCORING_HOST:?required}"
: "${BACKEND_IMAGE:?required}"
: "${FRONTEND_IMAGE:?required}"
: "${KUBECONFIG_B64:?required}"
: "${SCORING_EXPERIMENT_KEY:?required}"
[[ "$SCORING_HOST" =~ ^[a-z0-9][a-z0-9.-]+[a-z0-9]$ ]]
[[ "$BACKEND_IMAGE" =~ ^ghcr\.io/[a-z0-9._/-]+@sha256:[a-f0-9]{64}$ ]]
[[ "$FRONTEND_IMAGE" =~ ^ghcr\.io/[a-z0-9._/-]+@sha256:[a-f0-9]{64}$ ]]

umask 077
temp="$(mktemp -d)"
trap 'rm -rf -- "$temp"' EXIT
export KUBECONFIG="$temp/kubeconfig"
printf '%s' "$KUBECONFIG_B64" | base64 -d > "$KUBECONFIG"
printf '%s' "$SCORING_EXPERIMENT_KEY" > "$temp/SCORING_EXPERIMENT_KEY"

kubectl -n "$namespace" get secret scoring-tls >/dev/null
# Pin the previous revision of each component separately. The first rollout has no predecessor.
declare -A previous
for app in backend frontend; do
  previous[$app]="$(kubectl -n "$namespace" get deployment "$app" --ignore-not-found \
    -o 'jsonpath={.metadata.annotations.deployment\.kubernetes\.io/revision}')"
done
rollback() {
  local status=$?
  trap - ERR
  set +e
  for app in backend frontend; do
    rev="${previous[$app]}"
    if [[ "$rev" =~ ^[0-9]+$ ]]; then
      kubectl -n "$namespace" rollout undo "deployment/$app" --to-revision="$rev" &&
        kubectl -n "$namespace" rollout status "deployment/$app" --timeout=4m ||
        echo "::error::Manual recovery required for $app"
    else
      echo "::warning::No previous revision for $app"
    fi
  done
  exit "$status"
}
kubectl -n "$namespace" create secret generic scoring-secrets \
  --from-file=SCORING_EXPERIMENT_KEY="$temp/SCORING_EXPERIMENT_KEY" --dry-run=client -o yaml |
  kubectl apply --server-side -f -
trap rollback ERR
kubectl kustomize "deploy/k8s/$environment" | sed \
  -e "s|scoring.example.test|$SCORING_HOST|g" \
  -e "s|credit-backend:development|$BACKEND_IMAGE|g" \
  -e "s|credit-frontend:development|$FRONTEND_IMAGE|g" | kubectl apply -f -
kubectl -n "$namespace" rollout status deployment/backend --timeout=4m
kubectl -n "$namespace" rollout status deployment/frontend --timeout=4m
for sample in 1 2 3; do
  bash deploy/smoke.sh "https://$SCORING_HOST"
  sleep 3
done
trap - ERR

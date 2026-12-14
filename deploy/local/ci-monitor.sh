#!/usr/bin/env bash
# Post-deploy checks on the disposable CI cluster. No cloud credentials are used.
set -euo pipefail
export KUBECONFIG="${CREDIT_LAB:?missing lab directory}/k3config"
test "$(kubectl get nodes -o name)" = node/creditpj
for env in staging production; do
  ns="credit-$env"
  kubectl -n "$ns" get deploy,svc,ingress
  kubectl -n "$ns" port-forward svc/frontend 18180:8080 > "$CREDIT_LAB/$env-frontend.log" 2>&1 &
  web_pid=$!
  kubectl -n "$ns" port-forward svc/backend 18181:8000 > "$CREDIT_LAB/$env-backend.log" 2>&1 &
  api_pid=$!
  stop_proxies() {
    kill "$web_pid" "$api_pid" 2>/dev/null || true
    wait "$web_pid" "$api_pid" 2>/dev/null || true
  }
  trap stop_proxies EXIT
  for _ in {1..40}; do
    if grep -q 'Forwarding from' "$CREDIT_LAB/$env-frontend.log" && grep -q 'Forwarding from' "$CREDIT_LAB/$env-backend.log"; then break; fi
    sleep 0.3
  done
  bash deploy/smoke.sh http://127.0.0.1:18180
  curl -fsS --max-time 10 http://127.0.0.1:18181/health
  echo
  # The backend Service can have multiple replicas. Test and scrape the same forwarded pod.
  bash deploy/smoke.sh http://127.0.0.1:18181
  curl -fsS --max-time 10 http://127.0.0.1:18181/metrics > "$CREDIT_LAB/$env.prom"
  grep '^credit_model_predictions_total{' "$CREDIT_LAB/$env.prom"
  grep -E '^credit_http_requests_total\{.*status="200"' "$CREDIT_LAB/$env.prom"
  stop_proxies
  trap - EXIT
done
kubectl -n credit-production get hpa,pdb

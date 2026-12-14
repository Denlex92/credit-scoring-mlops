#!/usr/bin/env bash
# Deploy only to the project-specific K3s container. No external registry or cloud keys.
set -euo pipefail
umask 077
: "${CREDIT_LAB:?Set CREDIT_LAB to a private directory on the Linux filesystem}"
mkdir -p "$CREDIT_LAB"
export KUBECONFIG="$CREDIT_LAB/k3config"
docker exec creditpj-k3s cat /etc/rancher/k3s/k3s.yaml | sed 's/127.0.0.1:6443/127.0.0.1:16443/' > "$KUBECONFIG"
kubectl wait node/creditpj --for=condition=Ready --timeout=120s
for part in backend frontend; do
  image="creditpj-$part"
  tag=$(docker image inspect "$image:latest" --format '{{.Id}}' | cut -c8-19)
  docker tag "$image:latest" "$image:$tag"
  docker save "$image:$tag" | docker exec -i creditpj-k3s ctr -n k8s.io images import -
  echo "$image:$tag" > "$CREDIT_LAB/$part.image"
done
for env in staging production; do
  ns="credit-$env"
  host="$env.credit.test"
  kubectl apply -f "deploy/k8s/$env/namespace.yaml"
  if [[ ! -s "$CREDIT_LAB/$env.key" || ! -s "$CREDIT_LAB/$env.crt" ]] || ! openssl x509 -in "$CREDIT_LAB/$env.crt" -checkend 86400 -noout; then
    openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj "/CN=$host" \
      -addext "subjectAltName=DNS:$host" -keyout "$CREDIT_LAB/$env.key" -out "$CREDIT_LAB/$env.crt" 2>/dev/null
  fi
  kubectl -n "$ns" create secret tls scoring-tls --cert="$CREDIT_LAB/$env.crt" --key="$CREDIT_LAB/$env.key" \
    --dry-run=client -o yaml | kubectl apply --server-side -f -
  if ! kubectl -n "$ns" get secret scoring-secrets >/dev/null 2>&1; then
    openssl rand -hex 32 | tr -d '\n' > "$CREDIT_LAB/$env.experiment"
    kubectl -n "$ns" create secret generic scoring-secrets --from-file=SCORING_EXPERIMENT_KEY="$CREDIT_LAB/$env.experiment"
  fi
  kubectl kustomize "deploy/k8s/$env" | sed \
    -e "s|scoring.example.test|$host|g" \
    -e "s|credit-backend:development|$(cat "$CREDIT_LAB/backend.image")|g" \
    -e "s|credit-frontend:development|$(cat "$CREDIT_LAB/frontend.image")|g" | kubectl apply -f -
  for part in backend frontend; do
    kubectl -n "$ns" rollout status deployment/"$part" --timeout=180s
  done
  if [[ "$env" == staging ]]; then
    kubectl -n "$ns" port-forward svc/frontend 18089:8080 > "$CREDIT_LAB/port-forward.log" 2>&1 &
    pid=$!
    trap 'kill "$pid" 2>/dev/null || true' EXIT
    for _ in {1..30}; do
      if grep -q 'Forwarding from' "$CREDIT_LAB/port-forward.log"; then break; fi
      sleep 0.3
    done
    bash deploy/smoke.sh http://127.0.0.1:18089
    kill "$pid" 2>/dev/null || true
    trap - EXIT
  fi
done
kubectl get deployments,hpa,pdb -n credit-production

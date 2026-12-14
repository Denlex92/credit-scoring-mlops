# Локальный кластер K3s

Выполняйте команды из корня проекта в Bash на выделенной учебной машине с Docker, Compose, kubectl 1.32, Helm 3, OpenSSL, curl и Python 3. Используется привилегированный контейнер. Для Docker достаточно штатного Unix-сокета.

## Подготовка стенда

```bash
umask 077
export CREDIT_LAB="$(mktemp -d)"
export KUBECONFIG="$CREDIT_LAB/k3config"
docker compose -p creditpj build
docker run -d --name creditpj-k3s --privileged --tmpfs /run --tmpfs /var/run \
  -p 127.0.0.1:16443:6443 -v creditpj-k3s-data:/var/lib/rancher/k3s \
  rancher/k3s:v1.32.5-k3s1 server --tls-san 127.0.0.1 --disable traefik --disable servicelb --node-name creditpj
until docker exec creditpj-k3s kubectl get node creditpj >/dev/null 2>&1; do sleep 3; done
docker exec creditpj-k3s cat /etc/rancher/k3s/k3s.yaml | sed 's/127.0.0.1:6443/127.0.0.1:16443/' > "$KUBECONFIG"
kubectl wait node/creditpj --for=condition=Ready --timeout=180s
kubectl apply -f deploy/k8s/staging/namespace.yaml -f deploy/k8s/production/namespace.yaml
helm repo add traefik https://traefik.github.io/charts
helm repo add grafana https://grafana.github.io/helm-charts
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update
helm upgrade --install traefik traefik/traefik --version 43.0.0 -n ingress-system --create-namespace \
  -f deploy/k8s/traefik-values.yaml --set service.spec.type=NodePort --set deployment.replicas=1
kubectl create namespace monitoring
openssl rand -hex 21 | tr -d '\n' > "$CREDIT_LAB/grafana-pass"
kubectl -n monitoring create secret generic grafana-admin --from-literal=admin-user=admin --from-file=admin-password="$CREDIT_LAB/grafana-pass"
helm upgrade --install monitoring prometheus-community/kube-prometheus-stack --version 93.11.1 -n monitoring \
  -f deploy/monitoring/prometheus-values.yaml --set prometheusOperator.admissionWebhooks.enabled=false \
  --set prometheusOperator.tls.enabled=false --set prometheus.prometheusSpec.retention=3h \
  --set kubeControllerManager.enabled=false --set kubeScheduler.enabled=false --set kubeEtcd.enabled=false \
  --set kubeProxy.enabled=false --set nodeExporter.enabled=false
helm upgrade --install loki grafana/loki --version 7.7.0 -n monitoring -f deploy/monitoring/loki-values.yaml
helm upgrade --install alloy grafana/alloy --version 1.16.0 -n monitoring -f deploy/monitoring/alloy-values.yaml
kubectl apply -k deploy/monitoring
kubectl get pods -A
bash deploy/local/deploy.sh
```

Опции Prometheus Operator предназначены только для одноузловой лаборатории. Для облака используйте [основную инструкцию](../../docs/production.md). Не коммитьте каталог CREDIT_LAB. В нём находятся временные ключи TLS, пароль Grafana и kubeconfig. При повторной сборке образов ещё раз запустите `bash deploy/local/deploy.sh` для обновления обеих сред.

## Проверка

Дождитесь готовности Ingress и метрик. При ImagePullBackOff проверьте DNS и доступность реестров из контейнера K3s. Нагрузочный скрипт обращается к IP контейнера в локальном Linux Docker через порт 30443.

```bash
kubectl top pods -n credit-production
python3 deploy/local/load.py
LAB_CLIENTS=24 python3 deploy/local/load.py
kubectl get hpa -n credit-production
kubectl -n monitoring port-forward svc/monitoring-grafana 13001:80
```

Откройте http://127.0.0.1:13001 и используйте пользователя admin и локальный пароль из файла grafana-pass. Для остановки стенда выполните `docker stop creditpj-k3s` и `docker compose -p creditpj stop`. Для повторного запуска используйте `docker start creditpj-k3s` и `docker compose -p creditpj up -d --wait`.

## Тест Airflow с локальным S3

```bash
python3.11 -m venv .venv-airflow
source .venv-airflow/bin/activate
python -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.5.1
python -m pip install apache-airflow==2.11.0 'moto[server]>=5.1,<6' -r requirements-cycle.txt
bash deploy/local/airflow-test.sh
```

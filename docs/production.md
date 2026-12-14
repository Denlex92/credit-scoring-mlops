# Промышленное развёртывание кредитного скоринга

## Архитектура

```mermaid
flowchart LR
    U[Учебный клиент] --> I[Ingress TLS]
    I --> F[Frontend nginx]
    F --> A[FastAPI]
    A --> O[ONNX Runtime CPU]
    A --> P[Prometheus]
    A --> L[Alloy и Loki]
    P --> G[Grafana и алерты]
    L --> G
    B[Пакет данных и фактические исходы] --> S[Приватный Object Storage]
    S --> D[Airflow]
    D --> E[Evidently и контроль качества]
    D --> M[Проверенная версия кандидата]
    M --> S
    C[GitHub Actions] --> I
```

Проект расширяет действующий кредитный проект. В составе остаются исходный scikit-learn API и работа с DVC. Промышленный образ по умолчанию запускает ONNX FP32 на CPU. INT8 служит вторым вариантом эксперимента в staging. Для демонстрации используется открытая выборка UCI и отдельно сгенерированный поток.

## 1. Модель и бенчмарки

См. [метрики и воспроизведение](../reports/onnx/README.md). Для локального API укажите `MODEL_PATH=models/neural/credit_mlp.onnx` и `META_PATH=models/neural/model_meta.json` в окружении, запустите `python -m uvicorn src.api.app:app --port 8000`. HTTP-тест с 1, 4 и 16 клиентами:

```bash
python -m scripts.model_training.load_benchmark http://127.0.0.1:8000
```

Для облачного сравнения на CPU и GPU повторите `onnx_conversion benchmark` на соответствующих машинах с той же моделью и данными. Для GPU используйте сборку PyTorch с CUDA и `--device cuda`. Сохраните отдельные JSON-отчёты и запишите тип машины, число vCPU, RAM и GPU. Локальная начальная оценка ресурсов контейнера указана в Kubernetes-манифестах. Для выбора боевых лимитов замерьте p95, CPU и память при реальном профиле нагрузки.

Кластерный вариант проверки подготовлен в `deploy/k8s/benchmark.yaml`. Соберите `deploy/Dockerfile.benchmark` отдельно для CPU и GPU, для GPU добавьте `--build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu121`. Опубликуйте образы, замените примерные адреса в манифесте, примените задания и сохраните результаты через `kubectl logs job/scoring-cpu-benchmark` и `kubectl logs job/scoring-gpu-benchmark`. GPU должен быть доступен Kubernetes под ресурсом `nvidia.com/gpu`.

## 2. Облако

См. [Terraform для Yandex Cloud](../infra/terraform/README.md). Группа GPU выключена в примере переменных и включается на время проверки при наличии квоты.

## 3. Контейнеры и Kubernetes

```bash
docker compose up --build
bash deploy/smoke.sh http://127.0.0.1:8080
```

Для HPA в production установите Metrics Server и проверьте `kubectl top pods -n credit-production`. При среднем потреблении 65% от запроса CPU контроллер регулирует число реплик backend от 2 до 8. Стабилизация при уменьшении занимает 300 секунд. PDB сохраняют минимум по одной реплике при добровольном выселении подов.

Фронтенд доступен на порту 8080, backend — на 8000. Backend, Airflow и задания бенчмарка используют одинаковые артефакты из `models/neural`. При сборке каждый образ проверяет их на отложенных данных. Для новой поставки сначала обновите весь комплект моделей и метаданных командой `python -m scripts.model_training.onnx_conversion all`. Стадия `training` содержит DVC с поддержкой S3. Если настроен DVC remote, получайте версию сырого датасета через `dvc pull data/raw/UCI_Credit_Card.csv.dvc` и пересобирайте подготовленные данные до сборки. Конфигурацию доступа к DVC передавайте окружением или секретом CI.

На кластере создайте staging и production командой `kubectl apply -f deploy/k8s/staging/namespace.yaml -f deploy/k8s/production/namespace.yaml`. Установите Traefik в namespace `ingress-system` из репозитория `https://traefik.github.io/charts`, передав `--version 43.0.0 -f deploy/k8s/traefik-values.yaml`. Настройте DNS и TLS Secret `scoring-tls` для каждого домена. Разрешённые адреса клиентов задаются через `ingress_cidrs` Terraform. Для приватных GHCR-образов настройте pull secret у Kubernetes ServiceAccount, для публичных дополнительные ключи не нужны.

Чтобы проверить доступ к версии данных из контейнера, соберите отдельную стадию образа с DVC. Используйте приватный S3 remote с предварительно загруженной версией сырого CSV. Задайте переменную SCORING_BUCKET и экспортируйте ключи в окружение оболочки. В образе runtime ключей и DVC нет.

```bash
docker build --target training -f deploy/Dockerfile.backend -t credit-training:local .
docker run --rm -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e SCORING_BUCKET credit-training:local sh -ec '
  dvc remote add -d storage "s3://$SCORING_BUCKET/dvc"
  dvc remote modify storage endpointurl https://storage.yandexcloud.net
  dvc pull data/raw/UCI_Credit_Card.csv.dvc
'
```

## 4. CI/CD

После проверки образов GitHub Actions создаёт одноразовый K3s на изолированном runner. Задание `deploy-monitor` загружает проверенные образы, развёртывает staging и проверяет прогноз через Nginx. При успехе следует развёртывание в пространстве имён production. Финальная проверка охватывает готовность API, ответ модели и счётчики Prometheus в обеих средах. Для этой проверки применяется `kubectl port-forward`. Маршрут через Ingress и TLS отдельно проверен на стенде WSL. После завершения задания временный кластер удаляется.


Workflow `production.yml` собирает образы, проверяет запрос через frontend и сканирует оба образа. Публикация и выкладка запускаются для `main` при `CLOUD_DEPLOY_ENABLED=true`. Образы проходят по digest. Production запускается после проверочного запроса в staging и повторяет эту проверку после выкладки.

В GitHub создайте environments `staging` и `production`. Для каждого задайте `SCORING_HOST` и секреты `KUBECONFIG_B64`, `SCORING_EXPERIMENT_KEY`. Runner с меткой `credit-cloud` должен иметь доступ к API кластера, kubectl, bash, curl и Python. Используйте защищённые окружения и отдельные kubeconfig с правами на своё пространство. Скрипт требует существующий TLS Secret. Если rollout или один из трёх проверочных запросов внутри release.sh завершится ошибкой, скрипт попытается восстановить предыдущие ревизии обоих Deployment. Первая установка, Secrets и изменения Ingress требуют ручного вмешательства. Дополнительная проверка в конце job сигнализирует о сбое после релиза. См. [runbook](runbook.md).

## 5. Метрики, логи и алерты

```bash
kubectl create namespace monitoring
# Создайте Secret grafana-admin с ключами admin-user и admin-password.
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo add grafana https://grafana.github.io/helm-charts
helm repo update
helm upgrade --install monitoring prometheus-community/kube-prometheus-stack --version 93.11.1 -n monitoring -f deploy/monitoring/prometheus-values.yaml
helm upgrade --install loki grafana/loki --version 7.7.0 -n monitoring -f deploy/monitoring/loki-values.yaml
helm upgrade --install alloy grafana/alloy --version 1.16.0 -n monitoring -f deploy/monitoring/alloy-values.yaml
kubectl apply -k deploy/monitoring
kubectl -n monitoring port-forward svc/monitoring-grafana 3000:80
```

Prometheus собирает метрики API и инфраструктуры. Grafana показывает задержку, ошибки, нагрузку, память и варианты A/B. Alloy доставляет журналы приложений в Loki. Дашборд «Скоринг · Журналы API» показывает 5xx и запросы по окружениям. В Grafana Explore выберите Loki и введите `{app="backend"}`. Правила Prometheus и Grafana проверяют состояние подов, ошибки и задержку. Получателей уведомлений задайте по [runbook](runbook.md).

## 6. Evidently и A/B

```bash
python -m pip install -r requirements-monitoring.txt
python -m scripts.monitoring.drift_report data/processed/test.csv current.csv --out reports/production-drift
```

Передача заявок и созревших меток в бакет выполняется внешним источником. API не сохраняет финансовые данные в журналах. Пакет содержит те же входные столбцы, что и исходный датасет. Колонку `default.payment.next.month` можно заполнить позже, по фактическому исходу. Evidently формирует HTML-отчёт по признакам. JSON фиксирует долю изменившихся признаков, ROC-AUC, Brier и сдвиг ошибки по группам прогнозного риска при наличии исходов. Сигнал по калибровке требует проверки и может срабатывать при изменении состава клиентов. На небольших или пока не размеченных пакетах расчёт качества пропускается.

В staging включено распределение 80/20 между FP32 и INT8 для запросов с `X-Experiment-Subject`. Передавайте один стабильный непрозрачный ключ на участника. Ответ содержит `X-Model-Variant` и `X-Experiment-ID`. При отсутствии идентификатора применяется control. Если меняете долю или ключ распределения, задайте новый `EXPERIMENT_ID`. Для ретроспективной проверки добавьте `subject_id`, передайте `--candidate models/neural/credit_mlp_int8.onnx` и установите такие же `TREATMENT_PERCENT` и `SCORING_EXPERIMENT_KEY`. Для анализа реального эксперимента передайте фактические `served_variant` и `served_probability` вместе с исходами.

## 7. Airflow

```bash
python -m pip install -r requirements-airflow-job.txt
python -m scripts.model_training.retrain current.csv --trigger data
docker build -f deploy/Dockerfile.airflow -t REGISTRY/credit-airflow:TAG .
```

Опубликуйте образ в своём реестре. Установите официальный Helm chart Apache Airflow версии 1.18.0 с `deploy/airflow/values.yaml`, задав репозиторий образа и тег. В namespace Airflow нужен Secret `credit-airflow-storage` с `SCORING_BUCKET`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` и, при необходимости, `S3_ENDPOINT_URL`. Ограничьте доступ учётной записи нужными префиксами. Подготовьте профиль доступа к UI, метаданные, постоянное хранилище и пароль пользователей согласно инструкции Helm chart.

Пример установки после создания секрета и публикации образа с переменными AIRFLOW_REPOSITORY и AIRFLOW_TAG

~~~bash
helm repo add apache-airflow https://airflow.apache.org
helm repo update
helm upgrade --install credit-airflow apache-airflow/airflow --version 1.18.0 \
  -n airflow --create-namespace -f deploy/airflow/values.yaml \
  --set-string defaultAirflowRepository="$AIRFLOW_REPOSITORY" \
  --set-string defaultAirflowTag="$AIRFLOW_TAG"
~~~

Включите DAG в интерфейсе Airflow после проверки подключений. При повторном событии с тем же содержимым, исходной моделью, данными и типом запуска обработчик возвращает сохранённое решение. Для нового цикла с обновлённым кандидатом замените комплект моделей после проверки, пересоберите образы API и Airflow.

Airflow проверяет `incoming/latest.csv` ежедневно. Для событий загрузки данных или внешнего алерта вызовите Airflow REST API `POST /api/v1/dags/credit_model_retraining/dagRuns` от уполномоченного пользователя. Передайте:

```json
{"conf":{"trigger":"data","data_key":"incoming/batch-001.csv","version_id":"VERSION_ID"}}
```

Замените `data` на `drift` для запуска по сигналу. `version_id` можно опустить, если нужен текущий объект. Для обучения нужно минимум 200 новых размеченных строк. Исторические записи и совпадения с отложенным тестом исключаются из новых обучающих примеров. Кандидат сохраняется в приватный бакет после экспорта и проверки качества. Маркер `decision.json` публикуется последним. Включайте кандидата в A/B после ревью. Продвижение версии в production выполняется отдельной выкладкой.

Команда `python -m scripts.monitoring.trigger incoming/batch-001.csv VERSION_ID` отправляет такой запрос идемпотентно. Её можно вызвать из процесса загрузки. Для обработчика сигналов передайте `--reason drift --report reports/production-drift/drift_summary.json`. URL и учётные данные задаются через `AIRFLOW_API_URL`, `AIRFLOW_API_USER` и `AIRFLOW_API_PASSWORD`.

## Что проверено локально

- Исходный API, подготовка данных и модельный пайплайн прошли регрессионные тесты. ONNX FP32 и INT8 прошли проверку на отложенных данных.
- API вернул прогнозы из обоих ONNX-вариантов. Проверены устойчивое распределение по ключу участника, заголовки и счётчики Prometheus. Нагрузка проверена по HTTP с 1, 4 и 16 клиентами.
- Evidently показал нулевой дрейф при сравнении выборки с собой. Для учебного пакета из 900 синтетических строк дрейф обнаружен у 21 из 23 признаков. Локальный сценарий переобучения построил кандидата и пропустил его через порог качества. Это проверка пайплайна на синтетическом сдвиге.
- Terraform прошёл `validate` без удалённого состояния. Образы API и frontend собраны, проверены Trivy и установлены в локальные staging и production. Испытана замена backend по RollingUpdate. Установлены Prometheus, Grafana, Loki, Alloy, Alertmanager. Проверены серверные правила и передача события недоступности в Alertmanager.
- В Airflow выполнены три запуска в тестовом режиме с совместимым с S3 локальным сервисом. В кластере Airflow не устанавливался. Доступ к облачному бакету и реальное расписание требуют проверки.

[Результаты испытаний и локальное воспроизведение](../reports/live/README.md)

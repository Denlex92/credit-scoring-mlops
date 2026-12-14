# Кредитный скоринг с полным циклом MLOps

**Итоговый проект по дисциплине «Автоматизация процессов доставки и развёртывания моделей машинного обучения».**

Система оценивает вероятность дефолта по кредитной карте в следующем месяце. FastAPI принимает 23 признака клиента и возвращает вероятность, порог и класс. Сервис использует нейросеть в формате ONNX FP32. Для сравнения версий в staging часть запросов обрабатывает квантованная модель INT8.

[Архитектура](docs/production.md) · [Запуск и воспроизведение](docs/reproduction.md) · [Протокол испытаний](reports/live/README.md) · [Реагирование на инциденты](docs/runbook.md)

## Основные результаты

| Показатель | Результат | Условия измерения |
|---|---:|---|
| ROC-AUC | **0,76685** | 5 993 записи отложенной выборки |
| Ускорение инференса | **3,86 раза** | Медиана ONNX FP32 относительно PyTorch на CPU, одна запись |
| Уменьшение размера модели | **24,9%** | Динамическая квантизация INT8, с 19 730 до 14 824 байт |
| Пропускная способность | **479 запросов/с** | 24 клиента, HTTPS через Traefik и Nginx, p95 55,23 мс |
| Ошибки при нагрузке | **0 из 72 849** | Три серии по 85 секунд с 6, 12 и 24 клиентами |
| Масштабирование API | **2 → 8 реплик** | HPA по средней загрузке CPU на одном узле K3s |

Для одиночных запросов выбран ONNX FP32. На тестовой выборке он сохранил все классы исходной сети и показал минимальную медиану задержки. У INT8 файл меньше, но в режиме одиночного инференса изменились 20 из 5 993 классификаций. [Сравнение моделей и методика измерений](reports/onnx/README.md).

## Реализация проекта

| Этап | Реализация | Код и результаты |
|---|---|---|
| 1. Подготовка модели | Обучение MLP 23 → 64 → 32 → 1, экспорт в ONNX, проверка точности, квантизация и замеры CPU и GPU. | [Обучение и экспорт](scripts/model_training/onnx_conversion.py) · [Метрики](reports/onnx/validation.json) |
| 2. Облачная инфраструктура | Модули Terraform для сети, Managed Kubernetes, Object Storage и мониторинга в Yandex Cloud. Предусмотрены группы CPU и GPU и удалённое состояние в S3. | [Конфигурация](infra/terraform/) · [Тесты плана](infra/terraform/tests/infrastructure.tftest.hcl) |
| 3. Контейнеризация и оркестрация | Многостадийные сборки, DVC, ConfigMap, Secret, Ingress с TLS, сетевые политики, RollingUpdate и HPA. | [Backend](deploy/Dockerfile.backend) · [Frontend](deploy/Dockerfile.frontend) · [Манифесты](deploy/k8s/) |
| 4. CI/CD | GitHub Actions собирает образы, проверяет прогнозы и уязвимости, развёртывает сервисы и контролирует их доступность. | [Пайплайн](.github/workflows/production.yml) · [Проверка отката](reports/live/verification/rollback-k3s.txt) |
| 5. Мониторинг | Prometheus собирает метрики API и инфраструктуры. Alloy передаёт журналы в Loki. Правила оповещений охватывают недоступность, задержку и ошибки 5xx. | [Grafana](reports/live/verification/credit-scoring.png) · [Loki](reports/live/verification/credit-logs.png) · [Alertmanager](reports/live/alertmanager.json) |
| 6. Дрифт и версии моделей | Evidently выявляет сдвиги признаков. Изменения ROC-AUC, Brier score и калибровки по группам риска сигнализируют о снижении качества. A/B-маршрутизация сохраняет вариант для каждого участника. | [Мониторинг](scripts/monitoring/drift_report.py) · [A/B](reports/cycle/baseline/drift_summary.json) · [Дрифт](reports/cycle/dc21fc49586385b093a7a1f2dc31def0/monitor/drift_summary.json) |
| 7. Переобучение | DAG Airflow запускается по расписанию или событию. Кандидат проходит проверку конвертации и качества перед публикацией. | [DAG](deploy/airflow/dags/credit_retraining.py) · [Три сценария](reports/live/airflow.json) |

## Архитектура

```mermaid
flowchart LR
    Client["Клиент"] --> Ingress["Traefik · TLS"] --> Web["Nginx"] --> API["FastAPI"]
    API --> A["ONNX FP32"]
    API --> B["ONNX INT8"]
    API --> Prom["Prometheus"] --> Grafana["Grafana"]
    API --> Alloy["Alloy"] --> Loki["Loki"] --> Grafana
    Prom --> Alerts["Alertmanager"]
    Source["Заявки и фактические исходы"] --> Storage["Object Storage"]
    Storage --> DAG["Airflow"] --> Drift["Evidently"]
    Drift --> Train["Переобучение и валидация"]
    Train --> Registry["Версия кандидата в Object Storage"]
```

### Проверка доставки и отказоустойчивости

[Запуски CI/CD](https://github.com/Denlex92/credit-scoring-mlops/actions/workflows/ci-cd.yml) · [Запуски Production MLOps](https://github.com/Denlex92/credit-scoring-mlops/actions/workflows/production.yml) · [Отчёт Trivy](reports/live/trivy.json) · [Локальные тесты](reports/pytest.txt)

Задание `deploy-monitor` использует временный кластер K3s на runner GitHub Actions. После тестирования временный кластер удаляется. Публикация в GHCR и выкладка в облачный кластер выполняются отдельно при `CLOUD_DEPLOY_ENABLED=true`.

В тестовой среде staging новая ревизия с недоступным файлом модели не прошла проверку готовности. Предыдущая реплика продолжала обслуживать запросы. До сбоя, во время него и после отката вероятность дефолта для [контрольного запроса](scripts/sample_request.json) оставалась равной 0,68719.

### Мониторинг качества и переобучение

В синтетическом потоке из 900 строк Evidently обнаружил изменения 21 из 23 признаков. До получения меток обучение оставалось приостановленным. После поступления исходов кандидат прошёл проверку на исторической выборке. Результат `candidate_ready` допускает версию к дальнейшей оценке. Замена действующей модели требует отдельного релиза.

![Метрики приложения и ресурсов Kubernetes в Grafana](reports/live/verification/credit-scoring.png)

## Среда испытаний и ограничения

Контейнеры и два окружения Kubernetes проверены в Ubuntu WSL на одноузловом K3s. Замеры CPU и CUDA выполнены на одной рабочей станции с Intel Core i7-12700K и NVIDIA RTX 3090. Airflow 2.11.0 протестирован командой `airflow dags test` с локальным S3-совместимым сервисом Moto. Запуск планировщиком по времени и внешняя доставка уведомлений не проверялись.

Для Yandex Cloud подготовлена [конфигурация Terraform](infra/terraform/README.md). [Пять тестов плана](reports/live/verification/terraform.txt) пройдены с имитацией провайдера. Облачные ресурсы не создавались. [Запись и чтение состояния Terraform](reports/live/verification/state-roundtrip.json) проверены через S3 API локального Moto. Подключение к Yandex Object Storage и отказоустойчивость между зонами требуют отдельного испытания.

## Данные

Yeh, I. (2009). [Default of Credit Card Clients](https://doi.org/10.24432/C55S3H). UCI Machine Learning Repository. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

В исходной выборке 30 000 записей. После удаления идентификаторов и дубликатов, нормализации категорий и стратифицированного разбиения получены 23 972 строки для разработки и 5 993 для тестирования. [Базовая модель scikit-learn](BASELINE.md) сохранена для сравнения.

Исторические данные включают пол, возраст и семейное положение. Порог классификации выбран по F1 и служит для сравнения моделей. Для применения в кредитовании необходимы оценка справедливости и калибровки, проверка допустимости признаков и независимая валидация на актуальных данных.

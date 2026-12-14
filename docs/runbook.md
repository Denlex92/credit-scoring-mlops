# Реагирование на сбои

| Сигнал | Что проверить | Действие |
|---|---|---|
| CreditApiUnavailable | Pods, события и последние изменения Deployment. Проверьте probe, наличие ONNX и доступ Prometheus к Service. | Если ошибка связана с релизом, выполните откат. Проверьте внешний smoke-тест и targets Prometheus. |
| CreditApiHighErrorRate или сигнал Loki | Выберите namespace и под. Сопоставьте время с релизом, найдите статусы 5xx в Loki и traceback. | Приостановите продвижение версии. Устраните причину или откатите образ, затем снова проверьте прогноз. |
| CreditApiSlowPredictions | Графики p95, CPU throttling и память. Проверьте нагрузку и число работающих реплик. | Повторите замеры под контролируемой нагрузкой. Уточните requests, limits и число реплик. |
| Отчёт дрейфа или снижение качества | Проверьте сбор данных, меток, объём выборки и распределение по версиям. | Запустите переобучение по утверждённым данным. Сохраняйте старую версию до проверки новой. |

```bash
kubectl -n credit-production get pods
kubectl -n credit-production describe deployment backend
kubectl -n credit-production rollout undo deployment/backend
kubectl -n credit-production rollout status deployment/backend --timeout=4m
bash deploy/smoke.sh https://scoring.example.test
```

Конфигурация метрик готовит правила Prometheus/Alertmanager и Grafana. Для уведомлений добавьте контакт и политику маршрутизации в ваших экземплярах Alertmanager и Grafana. Проверьте доставку тестовым событием. В логах API хранятся маршрут, статус и время выполнения.

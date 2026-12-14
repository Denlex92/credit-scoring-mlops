# Воспроизведение результатов

## Локальный API

Команды выполняются из корня репозитория в Python 3.11. В Windows запуск автоматизирован в [start-demo.cmd](../start-demo.cmd). Для ручного запуска в PowerShell

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-demo.txt
.\.venv\Scripts\python.exe -m scripts.demo
```

В Linux и macOS

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-demo.txt
python -m scripts.demo
```

После запуска доступны [веб-форма](http://127.0.0.1:8000/demo/), [Swagger UI](http://127.0.0.1:8000/docs), [проверка готовности](http://127.0.0.1:8000/health) и [метрики](http://127.0.0.1:8000/metrics). Остановка выполняется сочетанием Ctrl+C.

### Тестовый запрос из второго окна PowerShell

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/predict -ContentType application/json -InFile scripts/sample_request.json
```

### Контейнеры

Для самостоятельного запуска Nginx и API предназначена команда `docker compose up --build`. Веб-форма доступна на [localhost:8080](http://127.0.0.1:8080/). Остановка выполняется командой `docker compose down`. Для Ubuntu WSL с работающим Docker Engine предусмотрены [start-wsl.cmd](../start-wsl.cmd) и [stop-wsl.cmd](../stop-wsl.cmd).

## Воспроизведение эксперимента

В активированном окружении Python 3.11 выполните команды ниже. Для теста на GPU заранее установите сборку PyTorch 2.5.1 с поддержкой CUDA. Для CPU доступен индекс `https://download.pytorch.org/whl/cpu`.

```bash
python -m pip install -r requirements-cycle.txt
python -m scripts.model_training.onnx_conversion validate
python -m pytest -q tests/test_production.py
python -m scripts.demo_cycle --out reports/retraining/demo
python -m scripts.model_training.onnx_conversion all --device auto --repeats 1000 --artifacts models/rebuilt --report reports/rebuilt
```

Демонстрация сначала сравнивает контрольную выборку с собой, затем обрабатывает 900 синтетических строк до и после получения исходов. Итог `candidate_ready` разрешает дальнейшее рассмотрение кандидата. Промышленная модель остаётся прежней. Для полной регрессии установите также `requirements.txt`, при отсутствии сырого CSV выполните `python -m src.data.download` и запустите `python -m pytest -q`. Проверка отката в Bash — `bash tests/rollback.sh`.


## Инфраструктура и переобучение

[Локальный K3s и Airflow](../deploy/local/README.md) · [Инфраструктура Yandex Cloud](../infra/terraform/README.md) · [Установка и сопровождение](production.md)

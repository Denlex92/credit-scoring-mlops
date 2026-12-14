# Yandex Cloud

Конфигурация содержит VPC с приватными рабочими узлами и NAT, региональный Managed Kubernetes, приватный версионируемый бакет артефактов и дашборд облачного мониторинга. Staging и production в типовой учебной конфигурации изолируются пространствами имён и политиками сети. Для независимой эксплуатации используйте отдельные состояния и кластеры.

1. Создайте отдельный приватный бакет состояния с версионированием. Бакет должен существовать до `terraform init`. Передайте авторизацию к нему через `AWS_ACCESS_KEY_ID` и `AWS_SECRET_ACCESS_KEY`, а авторизацию Yandex Terraform через `YC_TOKEN` или стандартную авторизацию провайдера.
2. Скопируйте `backend.hcl.example` и `terraform.tfvars.example` в `backend.hcl` и `terraform.tfvars`. Укажите разрешённый CIDR для администратора и runners, доступную версию Kubernetes, уникальное имя бакета артефактов и идентификаторы облака.
3. Из этой папки выполните `terraform init -backend-config=backend.hcl`, затем `terraform validate` и `terraform plan`. Запускайте операции с одним состоянием последовательно.
4. После проверки плана используйте `terraform apply`. Для отдельного облачного GPU-бенчмарка понадобится квота, доступность в зоне и переменная `enable_gpu=true`. Доступ к Kubernetes API нужен из разрешённой сети, включая CI runner.

Документация: [remote state](https://yandex.cloud/en/docs/terraform/tutorials/terraform-state-storage), [security groups](https://yandex.cloud/en/docs/managed-kubernetes/operations/connect/security-groups), [GPU](https://yandex.cloud/en/docs/managed-kubernetes/concepts/node-group/node-group-gpu).


## Автоматические проверки

Команды `terraform init -backend=false`, `terraform validate` и `terraform test` выполняются в каталоге `infra/terraform` без доступа к облаку. [Пять тестов](tests/infrastructure.tftest.hcl) проверяют план для трёх зон, отдельную группу GPU, приватность и версионирование бакета, запрет доступа со всех IPv4-адресов и обработку пустого списка администраторов. Используется имитация провайдера. Доступность квот, права и состояние реального облака этим способом не проверяются.


### Проверка удалённого состояния без облака

Скрипт [state_roundtrip.py](tests/state_roundtrip.py) использует параметры S3 из `versions.tf`. Временный бакет Moto работает на 127.0.0.1. Terraform записывает состояние изолированного объекта `terraform_data` и считывает его через `terraform state pull`. Проверяются совпадение идентификатора состояния, контрольное значение, версия объекта и отсутствие локального файла состояния. Ключи и учётная запись облака не используются.

```bash
python -m pip install "moto[server]>=5.1,<6" boto3
python tests/state_roundtrip.py
```

[Протокол S3-теста](../../reports/live/verification/state-roundtrip.json)

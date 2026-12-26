# Лист · конспект видеолекции

Приложение принимает название и публичный MP4 с Яндекс Диска. Преподаватель или студент может закрыть вкладку и позже скачать PDF из общей истории. Все посетители видят исходные ссылки и готовые конспекты. Для демонстрации подойдут публичные учебные материалы.

[Архитектура и диаграммы](ARCHITECTURE.md) · [Сценарии проверки](TESTING.md)

## Развёртывание

Нужны Terraform от 1.7, Docker с поддержкой linux/amd64, Python 3.10+ и Yandex Cloud CLI. Провайдер зафиксирован на 0.250.0. Учётной записи нужны права создавать ресурсы, назначать роли и обращаться к YDB, Object Storage и Container Registry. Работа сервисов тарифицируется.

Из корня репозитория в одном терминале Bash или Zsh с настроенным учебным профилем выполните команды по очереди.

```bash
source tools/session.sh
python3 tools/control.py doctor
terraform -chdir=deploy init
terraform -chdir=deploy validate
terraform -chdir=deploy test
terraform -chdir=deploy plan
terraform -chdir=deploy apply
python3 tools/control.py ready
terraform -chdir=deploy output -raw site && echo
```

Перед ответом `yes` проверьте имена и план. В ходе `apply` создаются таблица и бакет, собирается и публикуется образ, развёртываются контейнер, таймер и шлюз. Проверка `ready` читает статусы ревизии и таймера, открывает форму и историю по HTTPS. Готовность таймера к первому вызову может занять несколько минут.

Сценарий `session.sh` рассчитан на каталог вида `vvotNN` в текущем профиле, а `doctor` дополнительно проверяет учебное облако `vvot`. Для развёртывания в другом каталоге пропустите эти две команды. Задайте `TF_VAR_cloud_id`, `TF_VAR_folder_id`, `TF_VAR_prefix` и `YC_TOKEN` через окружение. Например, для настроенного профиля с подходящими правами выполните

```bash
export TF_VAR_cloud_id="$(yc config get cloud-id)"
export TF_VAR_folder_id="$(yc config get folder-id)"
export TF_VAR_prefix="study02"
export YC_TOKEN="$(yc iam create-token)"
```

Затем начните с `init`. Сборка и удаление образа получают IAM-токен из окружения. В конфигурации нет статических ключей. Не публикуйте состояние Terraform, токены, планы и журналы. Поставляемый файл блокировки получен на macOS arm64. На другой платформе при необходимости дополните контрольные суммы командой `terraform -chdir=deploy providers lock -platform=linux_amd64` для своей платформы.

## Проверка и удаление

Откройте адрес из `site`. Отправьте две разные видеолекции подряд. В истории нажимайте «Обновить». Тестовая конфигурация рассчитана на MP4 до 150 МиБ с русской или английской речью. Раз в минуту таймер обрабатывает два готовых к выполнению шага. После завершения всех задач проверьте приватность, совпадение PDF и очистку, скачайте нужные документы и сверьте план удаления.

```bash
python3 tools/control.py audit
terraform -chdir=deploy plan -destroy
terraform -chdir=deploy destroy
terraform -chdir=deploy state list
unset YC_TOKEN
```

Подтверждение `destroy` удаляет историю, документы, изображения контейнера и остальные ресурсы этого развёртывания. После прерывания сохраните `deploy/terraform.tfstate` и повторите план из той же папки с тем же каталогом и префиксом.

## Сервисы

API Gateway предоставляет HTTPS. Serverless Containers исполняет приложение. Таймер Cloud Functions запускает обработку. Container Registry хранит образ. Managed Service for YDB хранит очередь и историю. Object Storage хранит файлы. SpeechKit распознаёт речь. AI Studio формирует конспект с помощью YandexGPT. IAM и Resource Manager отвечают за разрешения и выбор каталога. Источником видео служит API Яндекс Диска.

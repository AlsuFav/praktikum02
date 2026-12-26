mock_provider "yandex" {}

variables {
  cloud_id  = "demo-cloud"
  folder_id = "demo-folder"
  prefix    = "vvot41"
}

run "safety" {
  command = plan
  assert {
    condition     = toset(keys(local.routes)) == toset(["/", "/lectures", "/download"]) && one(yandex_function_trigger.clock.container).path == "/internal/tick"
    error_message = "Проверьте разделение пользовательских и служебных путей."
  }
  assert {
    condition     = alltrue([for f in yandex_storage_bucket.archive.anonymous_access_flags : !f.read && !f.list && !f.config_read]) && alltrue([for r in yandex_storage_bucket.archive.lifecycle_rule : one(r.filter).prefix == "processing/" && one(r.expiration).days == 1])
    error_message = "Правило удаления должно применяться только к временным данным приватного бакета."
  }
  assert {
    condition     = alltrue([for n in [yandex_ydb_table.inbox.path, yandex_ydb_database_serverless.journal.name, yandex_storage_bucket.archive.bucket, yandex_function_trigger.clock.name, yandex_api_gateway.public.name, yandex_serverless_container.folio.name, yandex_iam_service_account.app.name, yandex_iam_service_account.invoke.name, yandex_container_registry.images.name] : startswith(n, "vvot41-")])
    error_message = "Все имена должны следовать входному префиксу."
  }
}

run "bad_prefix" {
  command = plan
  variables { prefix = "BadPrefix!" }
  expect_failures = [var.prefix]
}

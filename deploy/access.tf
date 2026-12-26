resource "yandex_iam_service_account" "app" {
  name = "${local.stem}-engine"
}

resource "yandex_iam_service_account" "invoke" {
  name = "${local.stem}-router"
}

locals {
  principal = "serviceAccount:${yandex_iam_service_account.app.id}"
}

resource "yandex_resourcemanager_folder_iam_member" "ai" {
  for_each  = toset(["ai.languageModels.user", "ai.speechkit-stt.user"])
  folder_id = var.folder_id
  member    = local.principal
  role      = each.value
}

resource "yandex_ydb_database_iam_member" "access" {
  database_id = yandex_ydb_database_serverless.journal.id
  member      = local.principal
  role        = "ydb.editor"
}

resource "yandex_storage_bucket_iam_binding" "objects" {
  bucket  = yandex_storage_bucket.archive.id
  role    = "storage.editor"
  members = [local.principal]
}

resource "yandex_container_registry_iam_binding" "pull" {
  registry_id = yandex_container_registry.images.id
  role        = "container-registry.images.puller"
  members     = [local.principal]
}

resource "yandex_serverless_container_iam_binding" "private" {
  container_id = yandex_serverless_container.folio.id
  role         = "serverless.containers.invoker"
  members      = ["serviceAccount:${yandex_iam_service_account.invoke.id}"]
}

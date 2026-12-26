resource "yandex_container_registry" "images" {
  name      = "${local.stem}-registry"
  folder_id = var.folder_id

  provisioner "local-exec" {
    when    = destroy
    command = "python3 ../tools/image.py empty"
    environment = {
      REGISTRY_ID = self.id
      REPO        = trimsuffix(self.name, "-registry")
    }
  }
}

locals {
  sources = concat(["Dockerfile", ".dockerignore", "requirements.txt"], [
    for f in sort(tolist(fileset("${path.module}/../src", "**"))) : "src/${f}"
    if !strcontains(f, "__pycache__") && !endswith(f, ".pyc") && !endswith(f, ".DS_Store")
  ])
  digest = sha256(join("|", [for f in local.sources : "${f}:${filesha256("${path.module}/../${f}")}"]))
  image  = "cr.yandex/${yandex_container_registry.images.id}/${local.stem}:${substr(local.digest, 0, 16)}"
}

resource "terraform_data" "publish" {
  triggers_replace = local.image
  provisioner "local-exec" {
    command     = "python3 ../tools/image.py publish"
    environment = { PUBLISH_IMAGE = local.image }
  }
}

resource "yandex_serverless_container" "folio" {
  name               = "${local.stem}-app"
  cores              = 1
  memory             = 2048
  core_fraction      = 100
  concurrency        = 1
  execution_timeout  = "300s"
  service_account_id = yandex_iam_service_account.app.id

  metadata_options {
    gce_http_endpoint = 1
  }

  image {
    url = local.image
    environment = {
      FOLDER     = var.folder_id
      ARCHIVE    = yandex_storage_bucket.archive.id
      YDB_URL    = yandex_ydb_database_serverless.journal.ydb_full_endpoint
      INBOX_NAME = yandex_ydb_table.inbox.path
    }
  }

  depends_on = [
    terraform_data.publish, yandex_container_registry_iam_binding.pull,
    yandex_ydb_database_iam_member.access, yandex_storage_bucket_iam_binding.objects,
    yandex_resourcemanager_folder_iam_member.ai
  ]
  lifecycle {
    postcondition {
      condition     = try(length(self.revision_id) > 0, false)
      error_message = "Нет активной ревизии. Проверьте образ, права и квоты контейнера."
    }
  }
}

resource "yandex_function_trigger" "clock" {
  name = "${local.stem}-minute"
  timer {
    cron_expression = "* * * * ? *"
  }
  container {
    id                 = yandex_serverless_container.folio.id
    path               = "/internal/tick"
    service_account_id = yandex_iam_service_account.invoke.id
  }
  depends_on = [yandex_serverless_container_iam_binding.private]
}

resource "yandex_ydb_database_serverless" "journal" {
  name                = "${local.stem}-db"
  folder_id           = var.folder_id
  deletion_protection = false
}

resource "yandex_ydb_table" "inbox" {
  path              = "${local.stem}-inbox"
  connection_string = yandex_ydb_database_serverless.journal.ydb_full_endpoint
  column {
    name     = "ticket"
    type     = "Utf8"
    not_null = true
  }
  column {
    name = "wake_at"
    type = "Int64"
  }
  column {
    name = "payload"
    type = "Utf8"
  }
  primary_key = ["ticket"]
}

resource "yandex_storage_bucket" "archive" {
  bucket        = "${local.stem}-${var.folder_id}"
  folder_id     = var.folder_id
  force_destroy = true
  anonymous_access_flags {
    read        = false
    list        = false
    config_read = false
  }
  lifecycle_rule {
    id      = "${local.stem}-expire"
    enabled = true
    filter { prefix = "processing/" }
    expiration { days = 1 }
  }
}

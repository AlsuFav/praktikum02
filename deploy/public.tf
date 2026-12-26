locals {
  integration = {
    type               = "serverless_containers"
    container_id       = yandex_serverless_container.folio.id
    service_account_id = yandex_iam_service_account.invoke.id
  }
  operation = {
    x-yc-apigateway-integration = local.integration
    responses                   = { "200" = { description = "OK" } }
  }
  routes = {
    "/" = { get = merge(local.operation, { operationId = "form" }) }
    "/lectures" = {
      get = merge(local.operation, { operationId = "history" })
      post = merge(local.operation, {
        operationId = "submit"
        responses   = { "303" = { description = "Created" }, "400" = { description = "Missing field" } }
      })
    }
    "/download" = {
      get = merge(local.operation, {
        operationId = "download"
        parameters  = [{ in = "query", name = "id", required = true, schema = { type = "string" } }]
      })
    }
  }
}

resource "yandex_api_gateway" "public" {
  name = "${local.stem}-gateway"
  spec = yamlencode({
    openapi = "3.0.0"
    info    = { title = local.stem, version = "1.0.0" }
    paths   = local.routes
  })
  depends_on = [yandex_serverless_container_iam_binding.private]
}

output "site" {
  value = "https://${trimsuffix(yandex_api_gateway.public.domain, ".")}"
}

output "archive" {
  value = yandex_storage_bucket.archive.id
}

output "revision" {
  value = yandex_serverless_container.folio.revision_id
}

output "timer" {
  value = yandex_function_trigger.clock.id
}

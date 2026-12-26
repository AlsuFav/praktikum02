terraform {
  required_version = ">= 1.7.0"
  required_providers {
    yandex = {
      source  = "yandex-cloud/yandex"
      version = "0.250.0"
    }
  }
}

variable "cloud_id" {
  type = string
}

variable "folder_id" {
  type = string
}

variable "prefix" {
  type    = string
  default = "vvot07"
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{0,15}[a-z0-9]$", var.prefix))
    error_message = "Префикс должен начинаться с буквы и содержать от 2 до 17 знаков."
  }
}

provider "yandex" {
  cloud_id  = var.cloud_id
  folder_id = var.folder_id
}

locals {
  stem = "${var.prefix}-folio"
}

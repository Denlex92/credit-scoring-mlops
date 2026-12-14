terraform {
  required_providers {
    yandex = {
      source = "yandex-cloud/yandex"
    }
  }
}

variable "folder_id" {
  type = string
}
variable "bucket" {
  type = string
}
resource "yandex_storage_bucket" "artifacts" {
  folder_id     = var.folder_id
  bucket        = var.bucket
  force_destroy = false
  versioning {
    enabled = true
  }
  anonymous_access_flags {
    read        = false
    list        = false
    config_read = false
  }
}
output "bucket" {
  value = yandex_storage_bucket.artifacts.bucket
}

output "versioning_enabled" {
  value = one(yandex_storage_bucket.artifacts.versioning).enabled
}
output "anonymous_read" {
  value = one(yandex_storage_bucket.artifacts.anonymous_access_flags).read
}

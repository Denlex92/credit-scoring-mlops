# Only the Terraform graph and provider schema are exercised. No live credentials.
mock_provider "yandex" {}

variables {
  cloud_id        = "test-cloud"
  folder_id       = "test-folder"
  artifact_bucket = "credit-lab-artifacts"
  cluster_version = "1.32"
  admin_cidrs     = ["192.0.2.10/32"]
}

run "regional_cpu" {
  command = plan
  assert {
    condition     = join(",", module.kubernetes.cpu_zones) == "ru-central1-a,ru-central1-b,ru-central1-d"
    error_message = "One CPU group per subnet is required."
  }
  assert {
    condition     = module.kubernetes.gpu_group_count == 0
    error_message = "GPU must be opt-in."
  }
  assert {
    condition     = module.storage.versioning_enabled && !module.storage.anonymous_read && output.artifact_bucket == var.artifact_bucket
    error_message = "Expected a private versioned artifact bucket."
  }
}
run "cpu_and_gpu" {
  command = plan
  variables {
    enable_gpu = true
  }
  assert {
    condition     = module.kubernetes.gpu_group_count == 1 && length(module.kubernetes.cpu_zones) == 3
    error_message = "A GPU group must supplement all three CPU groups."
  }
}
run "deny_public_admin" {
  command = plan
  variables {
    admin_cidrs = ["0.0.0.0/0"]
  }
  expect_failures = [var.admin_cidrs]
}
run "deny_public_ingress" {
  command = plan
  variables {
    ingress_cidrs = ["0.0.0.0/0"]
  }
  expect_failures = [var.ingress_cidrs]
}
run "deny_empty_admin" {
  command = plan
  variables {
    admin_cidrs = []
  }
  expect_failures = [var.admin_cidrs]
}

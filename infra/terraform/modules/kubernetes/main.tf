terraform {
  required_providers {
    yandex = {
      source = "yandex-cloud/yandex"
    }
  }
}

variable "name" {
  type = string
}
variable "folder_id" {
  type = string
}
variable "network_id" {
  type = string
}
variable "subnets" {
  type = map(string)
}
variable "security_group_id" {
  type = string
}
variable "cluster_version" {
  type = string
}
variable "enable_gpu" {
  type = bool
}
resource "yandex_iam_service_account" "master" {
  name      = "${var.name}-master"
  folder_id = var.folder_id
}
resource "yandex_iam_service_account" "node" {
  name      = "${var.name}-node"
  folder_id = var.folder_id
}
resource "yandex_resourcemanager_folder_iam_member" "master" {
  for_each  = toset(["k8s.clusters.agent", "vpc.publicAdmin", "load-balancer.admin"])
  folder_id = var.folder_id
  role      = each.value
  member    = "serviceAccount:${yandex_iam_service_account.master.id}"
}
resource "yandex_resourcemanager_folder_iam_member" "node" {
  folder_id = var.folder_id
  role      = "container-registry.images.puller"
  member    = "serviceAccount:${yandex_iam_service_account.node.id}"
}
resource "yandex_kubernetes_cluster" "this" {
  name                    = var.name
  folder_id               = var.folder_id
  network_id              = var.network_id
  service_account_id      = yandex_iam_service_account.master.id
  node_service_account_id = yandex_iam_service_account.node.id
  release_channel         = "REGULAR"
  cluster_ipv4_range      = "10.112.0.0/16"
  service_ipv4_range      = "10.96.0.0/16"
  network_implementation {
    cilium {}
  }
  master {
    version            = var.cluster_version
    public_ip          = true
    security_group_ids = [var.security_group_id]
    regional {
      region = "ru-central1"
      dynamic "location" {
        for_each = var.subnets
        content {
          zone      = location.key
          subnet_id = location.value
        }
      }
    }
  }
  depends_on = [yandex_resourcemanager_folder_iam_member.master, yandex_resourcemanager_folder_iam_member.node]
}
resource "yandex_kubernetes_node_group" "cpu" {
  for_each    = var.subnets
  cluster_id  = yandex_kubernetes_cluster.this.id
  name        = "${var.name}-cpu-${each.key}"
  node_labels = { workload = "cpu" }
  instance_template {
    platform_id = "standard-v3"
    network_interface {
      subnet_ids         = [each.value]
      security_group_ids = [var.security_group_id]
      nat                = false
    }
    resources {
      cores  = 4
      memory = 8
    }
    boot_disk {
      size = 64
      type = "network-ssd"
    }
  }
  allocation_policy {
    location {
      zone = each.key
    }
  }
  scale_policy {
    fixed_scale {
      size = 1
    }
  }
}
resource "yandex_kubernetes_node_group" "gpu" {
  count       = var.enable_gpu ? 1 : 0
  cluster_id  = yandex_kubernetes_cluster.this.id
  name        = "${var.name}-gpu"
  node_labels = { workload = "gpu" }
  node_taints = ["workload=gpu:NoSchedule"]
  instance_template {
    platform_id = "gpu-standard-v3"
    gpu_settings {
      gpu_environment = "runc_drivers_cuda"
    }
    network_interface {
      subnet_ids         = [var.subnets["ru-central1-a"]]
      security_group_ids = [var.security_group_id]
      nat                = false
    }
    resources {
      cores  = 28
      memory = 119
      gpus   = 1
    }
    boot_disk {
      size = 100
      type = "network-ssd"
    }
  }
  allocation_policy {
    location {
      zone = "ru-central1-a"
    }
  }
  scale_policy {
    fixed_scale {
      size = 1
    }
  }
}
output "cluster_id" {
  value = yandex_kubernetes_cluster.this.id
}

output "cpu_zones" {
  value = keys(yandex_kubernetes_node_group.cpu)
}
output "gpu_group_count" {
  value = length(yandex_kubernetes_node_group.gpu)
}

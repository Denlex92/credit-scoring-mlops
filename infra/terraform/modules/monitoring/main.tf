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
variable "name" {
  type = string
}
resource "yandex_monitoring_dashboard" "cluster" {
  folder_id = var.folder_id
  name      = "${var.name}-infrastructure"
  title     = "Credit scoring infrastructure"
  widgets {
    chart {
      chart_id       = "cpu"
      title          = "Compute CPU utilization"
      display_legend = true
      queries {
        target {
          query = "avg(cpu_usage{folderId=\"${var.folder_id}\", service=\"compute\"})"
        }
      }
    }
    position {
      x = 0
      y = 0
      w = 12
      h = 6
    }
  }
}
output "dashboard_id" {
  value = yandex_monitoring_dashboard.cluster.id
}

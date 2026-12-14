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
variable "admin_cidrs" {
  type = list(string)
}
variable "ingress_cidrs" {
  type = list(string)
}
locals {
  subnet_cidrs = {
    ru-central1-a = "10.31.1.0/24"
    ru-central1-b = "10.31.2.0/24"
    ru-central1-d = "10.31.3.0/24"
  }
}
resource "yandex_vpc_network" "this" {
  name      = var.name
  folder_id = var.folder_id
}
resource "yandex_vpc_gateway" "nat" {
  name      = "${var.name}-nat"
  folder_id = var.folder_id
  shared_egress_gateway {}
}
resource "yandex_vpc_route_table" "egress" {
  network_id = yandex_vpc_network.this.id
  name       = "${var.name}-egress"
  static_route {
    destination_prefix = "0.0.0.0/0"
    gateway_id         = yandex_vpc_gateway.nat.id
  }
}
resource "yandex_vpc_subnet" "this" {
  for_each       = local.subnet_cidrs
  name           = "${var.name}-${each.key}"
  zone           = each.key
  network_id     = yandex_vpc_network.this.id
  route_table_id = yandex_vpc_route_table.egress.id
  v4_cidr_blocks = [each.value]
}
resource "yandex_vpc_security_group" "cluster" {
  name       = "${var.name}-cluster"
  network_id = yandex_vpc_network.this.id
  ingress {
    protocol          = "ANY"
    predefined_target = "self_security_group"
  }
  ingress {
    protocol       = "TCP"
    port           = 443
    v4_cidr_blocks = var.admin_cidrs
  }
  ingress {
    protocol       = "TCP"
    port           = 6443
    v4_cidr_blocks = var.admin_cidrs
  }
  ingress {
    protocol          = "TCP"
    from_port         = 30000
    to_port           = 32767
    predefined_target = "loadbalancer_healthchecks"
  }
  ingress {
    protocol       = "TCP"
    port           = 30080
    v4_cidr_blocks = var.ingress_cidrs
  }
  ingress {
    protocol       = "TCP"
    port           = 30443
    v4_cidr_blocks = var.ingress_cidrs
  }
  ingress {
    protocol       = "ICMP"
    v4_cidr_blocks = values(local.subnet_cidrs)
  }
  ingress {
    protocol       = "ANY"
    v4_cidr_blocks = ["10.112.0.0/16", "10.96.0.0/16"]
  }
  egress {
    protocol       = "ANY"
    v4_cidr_blocks = ["0.0.0.0/0"]
  }
}
output "network_id" {
  value = yandex_vpc_network.this.id
}
output "subnets" {
  value = { for zone, subnet in yandex_vpc_subnet.this : zone => subnet.id }
}
output "security_group_id" {
  value = yandex_vpc_security_group.cluster.id
}

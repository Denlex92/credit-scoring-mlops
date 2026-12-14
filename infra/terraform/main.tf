module "vpc" {
  source        = "./modules/vpc"
  name          = var.name
  folder_id     = var.folder_id
  admin_cidrs   = var.admin_cidrs
  ingress_cidrs = length(var.ingress_cidrs) == 0 ? var.admin_cidrs : var.ingress_cidrs
}
module "kubernetes" {
  source            = "./modules/kubernetes"
  name              = var.name
  folder_id         = var.folder_id
  network_id        = module.vpc.network_id
  subnets           = module.vpc.subnets
  security_group_id = module.vpc.security_group_id
  cluster_version   = var.cluster_version
  enable_gpu        = var.enable_gpu
}
module "storage" {
  source    = "./modules/storage"
  folder_id = var.folder_id
  bucket    = var.artifact_bucket
}
module "monitoring" {
  source    = "./modules/monitoring"
  name      = var.name
  folder_id = var.folder_id
}
output "cluster_id" {
  value = module.kubernetes.cluster_id
}
output "artifact_bucket" {
  value = module.storage.bucket
}
output "monitoring_dashboard_id" {
  value = module.monitoring.dashboard_id
}

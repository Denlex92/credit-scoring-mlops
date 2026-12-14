variable "cloud_id" {
  type = string
}
variable "folder_id" {
  type = string
}
variable "name" {
  type    = string
  default = "credit-scoring"
}
variable "admin_cidrs" {
  description = "IP ranges allowed to access the Kubernetes API"
  type        = list(string)
  validation {
    condition     = length(var.admin_cidrs) > 0 && alltrue([for cidr in var.admin_cidrs : can(cidrnetmask(cidr)) && !endswith(cidr, "/0")])
    error_message = "Provide at least one valid restricted IPv4 CIDR."
  }
}
variable "artifact_bucket" {
  description = "Globally unique name for the private model/data bucket"
  type        = string
}
variable "ingress_cidrs" {
  description = "Optional client CIDRs for web ingress; defaults to admin_cidrs"
  type        = list(string)
  default     = []
  validation {
    condition     = alltrue([for cidr in var.ingress_cidrs : can(cidrnetmask(cidr)) && !endswith(cidr, "/0")])
    error_message = "Use explicit IPv4 client subnets for the scoring ingress."
  }
}
variable "cluster_version" {
  description = "Supported Kubernetes minor version for the selected release channel"
  type        = string
}
variable "enable_gpu" {
  description = "Provision a billable GPU node for benchmarks when quota is available"
  type        = bool
  default     = false
}

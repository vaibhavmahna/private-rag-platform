variable "subscription_id" {
  description = "Azure Subscription ID (leave empty to use the active 'az account show' or ARM_SUBSCRIPTION_ID)."
  type        = string
  default     = ""
}

variable "location" {
  description = "Azure region for the RKE2 VM (e.g., canadacentral, eastus2)."
  type        = string
  default     = "canadacentral"
}

variable "resource_group_name" {
  description = "Dedicated Azure Resource Group name."
  type        = string
  default     = "rg-private-rag-rke2"
}

variable "vm_name" {
  description = "Linux VM hostname running RKE2."
  type        = string
  default     = "rke2-private-rag-01"
}

variable "vm_size" {
  description = "4 vCPU / 16 GB RAM VM for CPU Ollama (qwen2.5:3b). Standard_D4as_v7 has 10 vCPU quota and active capacity in canadacentral."
  type        = string
  default     = "Standard_D4as_v7"
}

variable "use_spot_vm" {
  description = "Use Azure Spot pricing (requires >= 4 lowPriorityCores quota for B4ms; set false for standardBSFamily quota)."
  type        = bool
  default     = false
}

variable "os_disk_type" {
  description = "Managed OS disk SKU. StandardSSD_LRS saves ~65% vs Premium_LRS."
  type        = string
  default     = "StandardSSD_LRS"
}

variable "os_disk_size_gb" {
  description = "OS disk size in GB (64 GB fits Ubuntu + RKE2 + Ollama qwen2.5:3b + Postgres)."
  type        = number
  default     = 64
}

variable "create_acr" {
  description = "Create an Azure Container Registry (~$5/mo). Set false to use free GHCR (ghcr.io)."
  type        = bool
  default     = true
}

variable "auto_shutdown_time" {
  description = "Daily auto-shutdown time in HHMM 24h format (e.g., 2300) to prevent accidental overnight billing."
  type        = string
  default     = "2300"
}

variable "auto_shutdown_timezone" {
  description = "Windows timezone ID for daily auto-shutdown (e.g., 'Eastern Standard Time')."
  type        = string
  default     = "Eastern Standard Time"
}

variable "admin_username" {
  description = "Linux SSH admin username."
  type        = string
  default     = "azureuser"
}

variable "ssh_public_key" {
  description = "Raw SSH public key string (used in GitHub Actions via TF_VAR_ssh_public_key). Falls back to ssh_public_key_path."
  type        = string
  default     = ""
}

variable "ssh_public_key_path" {
  description = "Path to local SSH public key file (used when ssh_public_key is empty)."
  type        = string
  default     = "~/.ssh/id_ed25519.pub"
}

variable "admin_source_cidr" {
  description = "Your public IP in CIDR notation (e.g., 203.0.113.10/32) allowed for SSH (22) and Kubernetes API (6443)."
  type        = string
}

variable "dns_label_prefix" {
  description = "Prefix for the Azure-managed FQDN (<prefix>-<random>.<location>.cloudapp.azure.com)."
  type        = string
  default     = "privaterag"
}

variable "letsencrypt_email" {
  description = "Email address registered with Let's Encrypt ClusterIssuer for TLS renewal notices."
  type        = string
}

variable "rke2_version" {
  description = "RKE2 release version to install via cloud-init."
  type        = string
  default     = "v1.31.4+rke2r1"
}

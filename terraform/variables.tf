variable "kubeconfig_path" {
  description = "Path to kubeconfig file targeting the RKE2 cluster."
  type        = string
  default     = "~/.kube/config"
}

variable "kubeconfig_context" {
  description = "Optional kubeconfig context name."
  type        = string
  default     = ""
}

variable "namespace" {
  description = "Kubernetes namespace for the Private RAG Platform (enforces Pod Security restricted)."
  type        = string
  default     = "private-rag"
}

variable "release_name" {
  description = "Helm release name."
  type        = string
  default     = "private-rag"
}

variable "use_cpu_mode" {
  description = "Set true to layer values-cpu.yaml (Ollama Qwen2.5:3b + nomic-embed-text) when no GPU is present."
  type        = bool
  default     = true
}

variable "storage_class_name" {
  description = "StorageClass name provisioned on the RKE2 cluster (e.g., longhorn or local-path)."
  type        = string
  default     = "longhorn"
}

variable "app_image_repository" {
  description = "Container image repository for the FastAPI application."
  type        = string
  default     = "ghcr.io/vaibhavmahna/private-rag-platform"
}

variable "app_image_tag" {
  description = "Container image tag for the FastAPI application."
  type        = string
  default     = "1.0.0"
}

variable "ingress_host" {
  description = "FQDN for the Private RAG Platform Ingress."
  type        = string
}

variable "cert_manager_cluster_issuer" {
  description = "cert-manager ClusterIssuer name for TLS certificates."
  type        = string
  default     = "letsencrypt-prod"
}

variable "ingress_controller_namespace" {
  description = "Namespace running ingress-nginx. On RKE2, use 'kube-system'."
  type        = string
  default     = "kube-system"
}

variable "allow_model_internet_egress" {
  description = "Allow model pods outbound HTTPS to pull weights on first deploy. Set false afterward to air-gap models."
  type        = bool
  default     = true
}

variable "entra_tenant_id" {
  description = "Microsoft Entra ID tenant UUID."
  type        = string
}

variable "entra_client_id" {
  description = "Microsoft Entra ID App Registration client (application) ID."
  type        = string
}

variable "entra_users_group" {
  description = "Entra ID group Object ID (or name) allowed to use chat."
  type        = string
}

variable "entra_uploaders_group" {
  description = "Entra ID group Object ID (or name) allowed to upload and delete documents."
  type        = string
}

# --- Export these 3 secrets via environment variables (TF_VAR_*) rather than terraform.tfvars ---

variable "postgres_password" {
  description = "Postgres database password (export TF_VAR_postgres_password)."
  type        = string
  sensitive   = true
}

variable "entra_client_secret" {
  description = "Entra ID app registration client secret (export TF_VAR_entra_client_secret)."
  type        = string
  sensitive   = true
}

variable "oauth2_cookie_secret" {
  description = "32-byte base64url secret for oauth2-proxy session cookies (export TF_VAR_oauth2_cookie_secret)."
  type        = string
  sensitive   = true
}

# --- Optional: Private Container Registry (e.g., Azure Container Registry pull-only SP) ---

variable "registry_server" {
  description = "Optional private registry hostname (e.g., acrprivateragxxxxxx.azurecr.io)."
  type        = string
  default     = ""
}

variable "registry_username" {
  description = "Optional private registry pull username."
  type        = string
  default     = ""
}

variable "registry_password" {
  description = "Optional private registry pull password/token (export TF_VAR_registry_password)."
  type        = string
  default     = ""
  sensitive   = true
}

output "namespace" {
  description = "Kubernetes namespace where Private RAG Platform is deployed."
  value       = kubernetes_namespace_v1.private_rag.metadata[0].name
}

output "application_url" {
  description = "HTTPS URL for the Private RAG Platform."
  value       = "https://${var.ingress_host}"
}

output "model_mode" {
  description = "Active model serving mode (ollama CPU or vllm GPU)."
  value       = var.use_cpu_mode ? "ollama (CPU)" : "vllm (GPU)"
}

output "model_internet_egress_enabled" {
  description = "Whether model pods currently have outbound internet access."
  value       = var.allow_model_internet_egress
}

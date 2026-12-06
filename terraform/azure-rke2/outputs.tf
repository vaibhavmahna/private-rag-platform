output "resource_group_name" {
  description = "Azure Resource Group containing the RKE2 node and optional ACR."
  value       = azurerm_resource_group.rg.name
}

output "nsg_name" {
  description = "Network Security Group name (used for JIT CI deployment rules)."
  value       = azurerm_network_security_group.rke2.name
}

output "vm_name" {
  description = "Azure Linux VM name (use with 'az vm deallocate' to pause billing)."
  value       = azurerm_linux_virtual_machine.rke2.name
}

output "public_ip" {
  description = "Static Public IP of the RKE2 server."
  value       = azurerm_public_ip.rke2.ip_address
}

output "fqdn" {
  description = "Azure-managed HTTPS FQDN (use for ingress_host and Entra ID redirect URI)."
  value       = azurerm_public_ip.rke2.fqdn
}

output "entra_redirect_uri" {
  description = "Exact Redirect URI to register in Microsoft Entra ID."
  value       = "https://${azurerm_public_ip.rke2.fqdn}/oauth2/callback"
}

output "acr_name" {
  description = "Azure Container Registry short name (empty if create_acr=false)."
  value       = var.create_acr ? azurerm_container_registry.acr[0].name : ""
}

output "acr_login_server" {
  description = "ACR login server hostname (empty if create_acr=false)."
  value       = var.create_acr ? azurerm_container_registry.acr[0].login_server : ""
}

output "ssh_command" {
  description = "SSH command to inspect cloud-init bootstrap progress on the RKE2 node."
  value       = "ssh ${var.admin_username}@${azurerm_public_ip.rke2.fqdn}"
}

output "fetch_kubeconfig_command" {
  description = "Run this after bootstrap completes to configure local kubectl."
  value       = "mkdir -p ~/.kube && scp ${var.admin_username}@${azurerm_public_ip.rke2.fqdn}:~/.kube/config ~/.kube/config && sed -i '' 's/127.0.0.1/${azurerm_public_ip.rke2.fqdn}/g' ~/.kube/config && chmod 600 ~/.kube/config"
}


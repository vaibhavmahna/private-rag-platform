provider "azurerm" {
  features {}
  subscription_id                 = var.subscription_id != "" ? var.subscription_id : null
  resource_provider_registrations = "none"
}

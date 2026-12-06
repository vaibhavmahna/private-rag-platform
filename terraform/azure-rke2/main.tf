resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

resource "azurerm_resource_group" "rg" {
  name     = var.resource_group_name
  location = var.location

  tags = {
    project     = "private-rag-platform"
    environment = "learning-lowcost"
    managed_by  = "terraform"
  }
}

resource "azurerm_virtual_network" "vnet" {
  name                = "vnet-private-rag"
  address_space       = ["10.20.0.0/16"]
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
}

resource "azurerm_subnet" "rke2" {
  name                 = "snet-rke2-nodes"
  resource_group_name  = azurerm_resource_group.rg.name
  virtual_network_name = azurerm_virtual_network.vnet.name
  address_prefixes     = ["10.20.1.0/24"]
}

resource "azurerm_network_security_group" "rke2" {
  name                = "nsg-rke2-private-rag"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name

  # SSH restricted strictly to the admin workstation IP
  security_rule {
    name                       = "Allow-SSH-Admin-Only"
    priority                   = 100
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_range     = "22"
    source_address_prefix      = var.admin_source_cidr
    destination_address_prefix = "*"
  }

  # Kubernetes API (6443) restricted strictly to the admin workstation IP
  security_rule {
    name                       = "Allow-K8s-API-Admin-Only"
    priority                   = 110
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_range     = "6443"
    source_address_prefix      = var.admin_source_cidr
    destination_address_prefix = "*"
  }

  # HTTP (80) needed for cert-manager Let's Encrypt HTTP-01 challenge + HTTPS redirect
  security_rule {
    name                       = "Allow-HTTP-Ingress"
    priority                   = 120
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_range     = "80"
    source_address_prefix      = "Internet"
    destination_address_prefix = "*"
  }

  # HTTPS (443) for Ingress + Entra ID oauth2-proxy
  security_rule {
    name                       = "Allow-HTTPS-Ingress"
    priority                   = 130
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_range     = "443"
    source_address_prefix      = "Internet"
    destination_address_prefix = "*"
  }
}

resource "azurerm_public_ip" "rke2" {
  name                = "pip-rke2-private-rag"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
  allocation_method   = "Static"
  sku                 = "Standard"
  domain_name_label   = "${var.dns_label_prefix}-${random_string.suffix.result}"
}

resource "azurerm_network_interface" "rke2" {
  # checkov:skip=CKV_AZURE_119:Single-node low-cost RKE2 learning VM uses Static Public IP directly instead of paid LB/Bastion; SSH(22) and K8s(6443) locked to admin_source_cidr
  name                = "nic-rke2-private-rag"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name

  ip_configuration {
    name                          = "primary"
    subnet_id                     = azurerm_subnet.rke2.id
    private_ip_address_allocation = "Dynamic"
    public_ip_address_id          = azurerm_public_ip.rke2.id
  }
}

resource "azurerm_subnet_network_security_group_association" "rke2" {
  subnet_id                 = azurerm_subnet.rke2.id
  network_security_group_id = azurerm_network_security_group.rke2.id
}

resource "azurerm_network_interface_security_group_association" "rke2" {
  network_interface_id      = azurerm_network_interface.rke2.id
  network_security_group_id = azurerm_network_security_group.rke2.id
}

# Optional private Azure Container Registry (Basic ~$5/mo; set create_acr=false to use free GHCR)
resource "azurerm_container_registry" "acr" {
  count               = var.create_acr ? 1 : 0
  name                = "acrprivaterag${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
  sku                 = "Basic"
  admin_enabled       = false
}

resource "azurerm_linux_virtual_machine" "rke2" {
  name                            = var.vm_name
  resource_group_name             = azurerm_resource_group.rg.name
  location                        = azurerm_resource_group.rg.location
  size                            = var.vm_size
  priority                        = var.use_spot_vm ? "Spot" : "Regular"
  eviction_policy                 = var.use_spot_vm ? "Deallocate" : null
  max_bid_price                   = var.use_spot_vm ? -1 : null
  admin_username                  = var.admin_username
  disable_password_authentication = true
  allow_extension_operations      = false
  network_interface_ids           = [azurerm_network_interface.rke2.id]

  admin_ssh_key {
    username   = var.admin_username
    public_key = trimspace(var.ssh_public_key != "" ? var.ssh_public_key : file(pathexpand(var.ssh_public_key_path)))
  }

  os_disk {
    caching              = "ReadWrite"
    storage_account_type = var.os_disk_type
    disk_size_gb         = var.os_disk_size_gb
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = "latest"
  }

  custom_data = base64encode(templatefile("${path.module}/cloud-init.yaml.tftpl", {
    fqdn              = azurerm_public_ip.rke2.fqdn
    public_ip         = azurerm_public_ip.rke2.ip_address
    letsencrypt_email = var.letsencrypt_email
    rke2_version      = var.rke2_version
    admin_username    = var.admin_username
  }))

  tags = {
    project = "private-rag-platform"
    role    = "rke2-server"
  }
}

# Cost guardrail: automatically deallocate the VM every night so it never burns budget idle.
resource "azurerm_dev_test_global_vm_shutdown_schedule" "nightly_stop" {
  virtual_machine_id = azurerm_linux_virtual_machine.rke2.id
  location           = azurerm_resource_group.rg.location
  enabled            = true

  daily_recurrence_time = var.auto_shutdown_time
  timezone              = var.auto_shutdown_timezone

  notification_settings {
    enabled = false
  }
}

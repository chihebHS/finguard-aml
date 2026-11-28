# Event Hubs namespace exposing the Kafka protocol (Standard tier is the cheapest with Kafka).
# Billed per throughput unit-hour: create it for demos only (enable_eventhubs = false otherwise).

variable "name" { type = string }
variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "tags" { type = map(string) }
variable "hubs" {
  type    = list(string)
  default = ["transactions.raw", "alerts"]
}

resource "azurerm_eventhub_namespace" "ns" {
  name                          = var.name
  resource_group_name           = var.resource_group_name
  location                      = var.location
  sku                           = "Standard"
  capacity                      = 1
  minimum_tls_version           = "1.2"
  public_network_access_enabled = true
  tags                          = var.tags
}

resource "azurerm_eventhub" "hub" {
  for_each          = toset(var.hubs)
  name              = each.value
  namespace_id      = azurerm_eventhub_namespace.ns.id
  partition_count   = 3
  message_retention = 1
}

# Least privilege: the application can send and listen, not manage.
resource "azurerm_eventhub_namespace_authorization_rule" "app" {
  name                = "finguard-app"
  namespace_name      = azurerm_eventhub_namespace.ns.name
  resource_group_name = var.resource_group_name
  listen              = true
  send                = true
  manage              = false
}

output "namespace" { value = azurerm_eventhub_namespace.ns.name }
output "connection_string" {
  value     = azurerm_eventhub_namespace_authorization_rule.app.primary_connection_string
  sensitive = true
}

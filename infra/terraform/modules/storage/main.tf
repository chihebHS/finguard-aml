# ADLS Gen2 data lake: one container per layer, Entra ID (RBAC) access only.

variable "name" { type = string }
variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "tags" { type = map(string) }
variable "containers" {
  type    = list(string)
  default = ["landing", "bronze", "silver", "gold", "models"]
}

resource "azurerm_storage_account" "lake" {
  name                            = var.name
  resource_group_name             = var.resource_group_name
  location                        = var.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  account_kind                    = "StorageV2"
  is_hns_enabled                  = true # ADLS Gen2 hierarchical namespace
  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = false # no account keys: identities + RBAC only
  default_to_oauth_authentication = true
  tags                            = var.tags

  blob_properties {
    delete_retention_policy {
      days = 7
    }
  }
}

resource "azurerm_storage_container" "layer" {
  for_each              = toset(var.containers)
  name                  = each.value
  storage_account_id    = azurerm_storage_account.lake.id
  container_access_type = "private"
}

# Cost control: raw landing files move to the cool tier, then expire.
resource "azurerm_storage_management_policy" "lifecycle" {
  storage_account_id = azurerm_storage_account.lake.id

  rule {
    name    = "landing-tiering"
    enabled = true
    filters {
      blob_types   = ["blockBlob"]
      prefix_match = ["landing/"]
    }
    actions {
      base_blob {
        tier_to_cool_after_days_since_modification_greater_than = 30
        delete_after_days_since_modification_greater_than       = 180
      }
    }
  }
}

output "id" { value = azurerm_storage_account.lake.id }
output "name" { value = azurerm_storage_account.lake.name }
output "dfs_endpoint" { value = azurerm_storage_account.lake.primary_dfs_endpoint }

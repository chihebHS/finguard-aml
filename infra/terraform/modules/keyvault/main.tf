# Key Vault in RBAC mode: secrets are read by the app identity, written by the deployer.

variable "name" { type = string }
variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "tags" { type = map(string) }
variable "tenant_id" { type = string }
variable "secret_readers" {
  type        = map(string)
  description = "name => principal id granted 'Key Vault Secrets User'"
}
variable "secret_officers" {
  type        = map(string)
  description = "name => principal id granted 'Key Vault Secrets Officer'"
}

# Accepted risk (demo): the vault is reachable from public networks; access is still
# denied to anyone without an RBAC role. Consumption-plan Container Apps have no fixed
# egress IP and are not a "trusted Azure service", so a deny-by-default ACL would break
# secret references. Production target: VNet-integrated Container Apps environment +
# private endpoint for Key Vault, then default_action = "Deny". See ADR 0007.
#trivy:ignore:AVD-AZU-0013
resource "azurerm_key_vault" "kv" {
  name                       = var.name
  resource_group_name        = var.resource_group_name
  location                   = var.location
  tenant_id                  = var.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  soft_delete_retention_days = 7
  purge_protection_enabled   = false # demo environment: destroyed after each demo
  tags                       = var.tags
}

resource "azurerm_role_assignment" "readers" {
  for_each             = var.secret_readers
  scope                = azurerm_key_vault.kv.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = each.value
}

resource "azurerm_role_assignment" "officers" {
  for_each             = var.secret_officers
  scope                = azurerm_key_vault.kv.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = each.value
}

output "id" { value = azurerm_key_vault.kv.id }
output "uri" { value = azurerm_key_vault.kv.vault_uri }
output "officer_assignment_ids" { value = [for a in azurerm_role_assignment.officers : a.id] }

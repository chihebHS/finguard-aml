output "resource_group" { value = azurerm_resource_group.rg.name }
output "storage_account" { value = module.storage.name }
output "key_vault_uri" { value = module.keyvault.uri }
output "api_url" { value = module.api.url }
output "eventhubs_namespace" {
  value = var.enable_eventhubs ? module.eventhubs[0].namespace : null
}
output "app_identity_client_id" { value = azurerm_user_assigned_identity.app.client_id }
output "api_key" {
  value     = random_password.api_key.result
  sensitive = true # terraform output -raw api_key
}

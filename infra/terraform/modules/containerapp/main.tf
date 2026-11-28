# Alert API on Azure Container Apps (consumption plan, scales to zero when idle).
# Secrets are Key Vault references resolved with the app's user-assigned identity.

variable "prefix" { type = string }
variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "tags" { type = map(string) }
variable "log_analytics_id" { type = string }
variable "image" { type = string }
variable "identity_id" { type = string }
variable "identity_client_id" { type = string }
variable "env" {
  type        = map(string)
  description = "Plain environment variables"
}
variable "secrets" {
  type        = map(object({ env = string, key_vault_secret_id = string }))
  description = "secret name => env var + Key Vault secret id"
}

resource "azurerm_container_app_environment" "env" {
  name                       = "cae-${var.prefix}"
  resource_group_name        = var.resource_group_name
  location                   = var.location
  log_analytics_workspace_id = var.log_analytics_id
  tags                       = var.tags
}

resource "azurerm_container_app" "api" {
  name                         = "ca-${var.prefix}-api"
  resource_group_name          = var.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.env.id
  revision_mode                = "Single"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identity_id]
  }

  dynamic "secret" {
    for_each = var.secrets
    content {
      name                = secret.key
      key_vault_secret_id = secret.value.key_vault_secret_id
      identity            = var.identity_id
    }
  }

  ingress {
    external_enabled = true
    target_port      = 8000
    transport        = "auto"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 0 # scale to zero: no compute billed while idle
    max_replicas = 1

    container {
      name   = "api"
      image  = var.image
      cpu    = 1.0
      memory = "2Gi"

      env {
        name  = "AZURE_CLIENT_ID" # DefaultAzureCredential picks the user-assigned identity
        value = var.identity_client_id
      }
      dynamic "env" {
        for_each = var.env
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = var.secrets
        content {
          name        = env.value.env
          secret_name = env.key
        }
      }

      liveness_probe {
        transport = "HTTP"
        path      = "/health"
        port      = 8000
      }
      readiness_probe {
        transport = "HTTP"
        path      = "/health"
        port      = 8000
      }
    }
  }
}

output "url" { value = "https://${azurerm_container_app.api.ingress[0].fqdn}" }

# Alert API on Azure Container Apps (consumption plan, scales to zero when idle).
# Secret values come from Key Vault via Terraform: new environments are created in
# "Express" mode, which rejects Key Vault secret references (see ADR 0007).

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
  type        = map(object({ env = string, value = string }))
  description = "secret name => env var + value (sourced from Key Vault)"
  sensitive   = true
}

resource "azurerm_container_app_environment" "env" {
  name                       = "cae-${var.prefix}"
  resource_group_name        = var.resource_group_name
  location                   = var.location
  log_analytics_workspace_id = var.log_analytics_id
  tags                       = var.tags

  # Workload-profiles environment with the serverless Consumption profile: same per-use
  # billing and free grant, but unlike "express" environments it supports Key Vault
  # secret references.
  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }
}

resource "azurerm_container_app" "api" {
  name                         = "ca-${var.prefix}-api"
  resource_group_name          = var.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.env.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identity_id]
  }

  dynamic "secret" {
    for_each = nonsensitive(toset(keys(var.secrets)))
    content {
      name  = secret.value
      value = var.secrets[secret.value].value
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
        for_each = nonsensitive(toset(keys(var.secrets)))
        content {
          name        = nonsensitive(var.secrets[env.value].env)
          secret_name = env.value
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

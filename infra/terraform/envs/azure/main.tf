# FinGuard AML on Azure, demo environment.
# Everything is created for a demo and destroyed afterwards (see docs/runbooks/azure-demo.md).
#   terraform init && terraform apply -var-file=demo.tfvars
#   terraform destroy -var-file=demo.tfvars

terraform {
  required_version = ">= 1.9"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.14"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
  # Local state by default. For team use, uncomment and point to a state storage account:
  # backend "azurerm" {
  #   resource_group_name  = "rg-tfstate"
  #   storage_account_name = "<tfstate account>"
  #   container_name       = "tfstate"
  #   key                  = "finguard-dev.tfstate"
  #   use_azuread_auth     = true
  # }
}

provider "azurerm" {
  features {
    key_vault {
      purge_soft_delete_on_destroy = true
    }
    resource_group {
      prevent_deletion_if_contains_resources = false
    }
  }
  storage_use_azuread = true # the lake has shared keys disabled

  # Register only what this stack uses, not the provider's default set of dozens of
  # resource providers (slow, noisy and unnecessary on a fresh subscription).
  resource_provider_registrations = "none"
  resource_providers_to_register = [
    "Microsoft.App",
    "Microsoft.Authorization",
    "Microsoft.Consumption",
    "Microsoft.EventHub",
    "Microsoft.Insights",
    "Microsoft.KeyVault",
    "Microsoft.ManagedIdentity",
    "Microsoft.OperationalInsights",
    "Microsoft.Storage",
  ]
}

data "azurerm_client_config" "current" {}

resource "random_string" "suffix" {
  length  = 5
  upper   = false
  special = false
}

locals {
  prefix = "finguard-${var.environment}"
  flat   = "finguard${var.environment}${random_string.suffix.result}" # globally unique names
  tags = {
    project     = "finguard-aml"
    environment = var.environment
    managed_by  = "terraform"
    cost_center = "portfolio-demo"
  }
}

resource "azurerm_resource_group" "rg" {
  name     = "rg-${local.prefix}"
  location = var.location
  tags     = local.tags
}

# The application's identity: no secrets, access granted by RBAC.
resource "azurerm_user_assigned_identity" "app" {
  name                = "id-${local.prefix}-app"
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
  tags                = local.tags
}

module "storage" {
  source              = "../../modules/storage"
  name                = substr("st${local.flat}", 0, 24)
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
  tags                = local.tags
}

resource "azurerm_role_assignment" "lake_app" {
  scope                = module.storage.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_user_assigned_identity.app.principal_id
}

# The deployer (you via az login, or the CI identity) seeds data and publishes the model.
resource "azurerm_role_assignment" "lake_deployer" {
  scope                = module.storage.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = data.azurerm_client_config.current.object_id
}

module "keyvault" {
  source              = "../../modules/keyvault"
  name                = substr("kv-${local.flat}", 0, 24)
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
  tags                = local.tags
  tenant_id           = data.azurerm_client_config.current.tenant_id
  secret_readers      = { app = azurerm_user_assigned_identity.app.principal_id }
  secret_officers     = { deployer = data.azurerm_client_config.current.object_id }
}

module "eventhubs" {
  count               = var.enable_eventhubs ? 1 : 0
  source              = "../../modules/eventhubs"
  name                = "evhns-${local.flat}"
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
  tags                = local.tags
}

module "monitoring" {
  source              = "../../modules/monitoring"
  prefix              = local.prefix
  resource_group_name = azurerm_resource_group.rg.name
  resource_group_id   = azurerm_resource_group.rg.id
  location            = azurerm_resource_group.rg.location
  tags                = local.tags
  budget_amount       = var.budget_amount
  budget_start        = var.budget_start
  alert_emails        = var.alert_emails
}

# --- secrets ---------------------------------------------------------------------------

resource "random_password" "api_key" {
  length  = 40
  special = false
}

resource "azurerm_key_vault_secret" "api_key" {
  name         = "api-key"
  value        = random_password.api_key.result
  key_vault_id = module.keyvault.id
  depends_on   = [module.keyvault]
}

resource "azurerm_key_vault_secret" "eventhubs" {
  count        = var.enable_eventhubs ? 1 : 0
  name         = "eventhubs-connection-string"
  value        = module.eventhubs[0].connection_string
  key_vault_id = module.keyvault.id
  depends_on   = [module.keyvault]
}

# The LLM key is never written by Terraform: set it with
#   az keyvault secret set --vault-name <kv> --name copilot-api-key --value <key>
# then apply with enable_copilot = true. Note: Express environments reject Key Vault
# references, so the value is read here and therefore lands in the (protected) state.
data "azurerm_key_vault_secret" "copilot" {
  count        = var.enable_copilot ? 1 : 0
  name         = "copilot-api-key"
  key_vault_id = module.keyvault.id
}

# --- application -------------------------------------------------------------------------

module "api" {
  source              = "../../modules/containerapp"
  prefix              = local.prefix
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
  tags                = local.tags
  log_analytics_id    = module.monitoring.log_analytics_id
  image               = var.image
  identity_id         = azurerm_user_assigned_identity.app.id
  identity_client_id  = azurerm_user_assigned_identity.app.client_id

  env = merge(
    {
      FINGUARD_ENV                   = "azure"
      FINGUARD_STORAGE__ACCOUNT_NAME = module.storage.name
      FINGUARD_ML__MODEL_DIR         = "az://models/champion"
      # Settings validation requires a namespace; Kafka is only used when Event Hubs exists.
      FINGUARD_STREAMING__EVENTHUBS_NAMESPACE = var.enable_eventhubs ? module.eventhubs[0].namespace : "disabled"
    },
    var.enable_eventhubs ? {} : { FINGUARD_STREAMING__EVENTHUBS_CONNECTION_STRING = "disabled" },
  )

  # Values read back from Key Vault (the source of truth) and stored in the app's
  # encrypted secret store.
  secrets = merge(
    { api-key = { env = "FINGUARD_SERVING__API_KEY", value = azurerm_key_vault_secret.api_key.value } },
    var.enable_eventhubs ? { eventhubs = { env = "FINGUARD_STREAMING__EVENTHUBS_CONNECTION_STRING", value = azurerm_key_vault_secret.eventhubs[0].value } } : {},
    var.enable_copilot ? { copilot = { env = "FINGUARD_COPILOT__API_KEY", value = data.azurerm_key_vault_secret.copilot[0].value } } : {},
  )

  depends_on = [azurerm_role_assignment.lake_app, module.keyvault]
}

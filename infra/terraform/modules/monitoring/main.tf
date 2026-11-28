# Logs, application telemetry and the budget guardrail.

variable "prefix" { type = string }
variable "resource_group_name" { type = string }
variable "resource_group_id" { type = string }
variable "location" { type = string }
variable "tags" { type = map(string) }
variable "budget_amount" { type = number }
variable "budget_start" {
  type        = string
  description = "First day of the current month, e.g. 2026-12-01T00:00:00Z"
}
variable "alert_emails" { type = list(string) }

resource "azurerm_log_analytics_workspace" "logs" {
  name                = "log-${var.prefix}"
  resource_group_name = var.resource_group_name
  location            = var.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
  daily_quota_gb      = 0.5 # hard cap: stays inside the 5 GB/month free allowance
  tags                = var.tags
}

resource "azurerm_application_insights" "app" {
  name                = "appi-${var.prefix}"
  resource_group_name = var.resource_group_name
  location            = var.location
  workspace_id        = azurerm_log_analytics_workspace.logs.id
  application_type    = "web"
  tags                = var.tags
}

# Budget on the resource group: e-mail at 50 %, 80 % and 100 % (forecast) of the amount.
resource "azurerm_consumption_budget_resource_group" "budget" {
  name              = "budget-${var.prefix}"
  resource_group_id = var.resource_group_id
  amount            = var.budget_amount
  time_grain        = "Monthly"

  time_period {
    start_date = var.budget_start
  }

  dynamic "notification" {
    for_each = { actual50 = [50, "Actual"], actual80 = [80, "Actual"], forecast100 = [100, "Forecasted"] }
    content {
      enabled        = true
      threshold      = notification.value[0]
      threshold_type = notification.value[1]
      operator       = "GreaterThanOrEqualTo"
      contact_emails = var.alert_emails
    }
  }
}

output "log_analytics_id" { value = azurerm_log_analytics_workspace.logs.id }
output "app_insights_connection_string" {
  value     = azurerm_application_insights.app.connection_string
  sensitive = true
}

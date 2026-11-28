variable "environment" {
  type    = string
  default = "dev"
  validation {
    condition     = can(regex("^[a-z0-9]{2,6}$", var.environment))
    error_message = "2-6 lowercase letters or digits (used in global resource names)."
  }
}

variable "location" {
  type    = string
  default = "germanywestcentral"
}

variable "image" {
  type        = string
  description = "API image, e.g. ghcr.io/<owner>/finguard-aml:<git sha>"
}

variable "enable_eventhubs" {
  type        = bool
  default     = false
  description = "Event Hubs Standard is billed hourly: enable only for streaming demos."
}

variable "enable_copilot" {
  type        = bool
  default     = false
  description = "Requires the copilot-api-key secret to exist in Key Vault first."
}

variable "budget_amount" {
  type        = number
  default     = 30
  description = "Monthly budget (USD) for the resource group; alerts at 50/80/100 %."
}

variable "budget_start" {
  type        = string
  description = "First day of the current month in RFC 3339, e.g. 2026-12-01T00:00:00Z"
}

variable "alert_emails" {
  type        = list(string)
  description = "Budget alert recipients (keep them in demo.tfvars, which is git-ignored)."
}

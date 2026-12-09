variable "prefix" {
  description = "Name prefix for every resource."
  type        = string
}

variable "package" {
  description = "This Lambda's zip: its local path and base64 SHA-256."
  type        = object({ path = string, hash = string })
}

variable "anthropic_layer_arn" {
  description = "Lambda layer holding the anthropic Python SDK."
  type        = string
}

variable "anthropic_secret_arn" {
  description = "Secrets Manager secret holding the gateway's api_key and base_url as JSON."
  type        = string
}

variable "anthropic_model_id" {
  description = "Model that splits the exclusions, as the gateway names it."
  type        = string
}

variable "timeout_seconds" {
  type = number
}

variable "log_retention_days" {
  type = number
}

variable "split_workers" {
  description = "Exclusions split at once within one invocation. Keep it within the API rate limit."
  type        = number
  default     = 8
}

variable "derived_bucket" {
  description = "Write-once bucket holding each PDS's catalogue, splits and conditions."
  type        = object({ id = string, arn = string })
}

variable "pds_table" {
  type = object({ name = string, arn = string })
}

variable "pds_conditions_queue_arn" {
  description = "Queue of pds ids whose bundles are published."
  type        = string
}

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
  description = "Model id as the gateway names it."
  type        = string
}

variable "timeout_seconds" {
  type = number
}

variable "log_retention_days" {
  type = number
}

variable "max_concurrency" {
  description = "Most fact extractor instances SQS may run at once. Minimum 2."
  type        = number
}

variable "evidence_bucket" {
  description = "Write-once bucket holding the claim copy whose text the facts are taken from."
  type        = object({ id = string, arn = string })
}

variable "claims_table" {
  type = object({ name = string, arn = string })
}

variable "fact_extractor_queue_arn" {
  description = "Queue of screened claim ids."
  type        = string
}

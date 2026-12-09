variable "prefix" {
  description = "Name prefix for every resource."
  type        = string
}

variable "account_id" {
  description = "AWS account id; only S3 in this account may invoke the function."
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
  description = "Model that writes the descriptions, as the gateway names it."
  type        = string
}

variable "timeout_seconds" {
  type = number
}

variable "log_retention_days" {
  type = number
}

variable "pds_sources_bucket" {
  description = "Bucket a sensei uploads each PDS's Markdown to, as <product>/<pds_id>.md."
  type        = object({ id = string, arn = string })
}

variable "knowledge_bucket" {
  description = "Write-once bucket that receives each PDS's OKF bundle."
  type        = object({ id = string, arn = string })
}

variable "derived_bucket" {
  description = "Write-once bucket that receives each PDS's exclusion catalogue."
  type        = object({ id = string, arn = string })
}

variable "pds_table" {
  type = object({ name = string, arn = string })
}

variable "failure_queue_arn" {
  description = "Queue that receives upload events the function failed on after its retries."
  type        = string
}

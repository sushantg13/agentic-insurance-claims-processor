variable "prefix" {
  description = "Name prefix for every resource."
  type        = string
}

variable "account_id" {
  type = string
}

variable "region" {
  type = string
}

variable "api_package" {
  description = "The portal API Lambda's zip: its local path and base64 SHA-256."
  type        = object({ path = string, hash = string })
}

variable "web_layer_arn" {
  description = "The layer holding FastAPI and Mangum (scripts/build_portal_layer.sh)."
  type        = string
}

variable "web_dist_dir" {
  description = "The built web page (npm run build in src/ui/web)."
  type        = string
}

variable "log_retention_days" {
  type = number
}

variable "allowed_email_domain" {
  description = "The only email domain the API accepts."
  type        = string
}

variable "cognito_issuer" {
  description = "The user pool's token issuer URL."
  type        = string
}

variable "cognito_client_id" {
  description = "The web page's user pool client: the audience of the tokens API Gateway accepts."
  type        = string
}

variable "claims_table" {
  type = object({ name = string, arn = string })
}

variable "evidence_bucket" {
  type = object({ id = string, arn = string })
}

variable "knowledge_bucket" {
  type = object({ id = string, arn = string })
}

variable "log_groups" {
  description = "Stage name to log group name, for the claim logs page."
  type        = map(string)
}

variable "dead_letter_queues" {
  description = "Queue name to dead-letter queue URL, for the health counts."
  type        = map(string)
}

variable "dead_letter_queue_arns" {
  description = "Queue name to dead-letter queue ARN, for the permission to count them."
  type        = map(string)
}

variable "pds_table" {
  type = object({ name = string, arn = string, stream_arn = string })
}

variable "intake_log_table" {
  type = object({ name = string, arn = string })
}

variable "pds_sources_bucket" {
  type = object({ id = string, arn = string })
}

variable "inbox_bucket" {
  type = object({ id = string, arn = string })
}

variable "local_origins" {
  description = "Extra page addresses that may upload, such as the local portal from scripts/ui.sh."
  type        = list(string)
}

variable "audit_table" {
  type = object({ name = string, arn = string })
}

variable "project" {
  type = string
}

variable "env" {
  type = string
}

variable "repo_url" {
  description = "Where the developer pages' code links go: the repository's web address."
  type        = string
}

variable "model_prices" {
  description = "US dollars per million tokens by model, for the cost of each step. Empty uses Anthropic's list prices."
  type        = map(object({ input = number, output = number, cache_read = number, cache_write = number }))
}

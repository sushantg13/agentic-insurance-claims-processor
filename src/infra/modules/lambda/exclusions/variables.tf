variable "prefix" {
  description = "Name prefix for every resource."
  type        = string
}

variable "package" {
  description = "This Lambda's zip: its local path and base64 SHA-256."
  type        = object({ path = string, hash = string })
}

variable "jev_secret_arn" {
  description = "Secrets Manager secret holding TypeSafe's key as JSON."
  type        = string
}

variable "jev_secret_field" {
  description = "The field of the secret's JSON that holds the key."
  type        = string
}

variable "timeout_seconds" {
  type = number
}

variable "log_retention_days" {
  type = number
}

variable "max_concurrency" {
  description = "Most exclusions instances SQS may run at once. Minimum 2."
  type        = number
}

variable "evidence_bucket" {
  description = "Write-once bucket holding the claim copy, and receiving Jev's request and response."
  type        = object({ id = string, arn = string })
}

variable "derived_bucket" {
  description = "Bucket holding each PDS's exclusion catalogue, made by PDS ingestion."
  type        = object({ id = string, arn = string })
}

variable "claims_table" {
  type = object({ name = string, arn = string })
}

variable "exclusions_queue_arn" {
  description = "Queue of covered claim ids."
  type        = string
}

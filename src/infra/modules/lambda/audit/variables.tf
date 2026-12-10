variable "prefix" {
  description = "Name prefix for every resource."
  type        = string
}

variable "package" {
  description = "This Lambda's zip: its local path and base64 SHA-256."
  type        = object({ path = string, hash = string })
}

variable "timeout_seconds" {
  type = number
}

variable "log_retention_days" {
  type = number
}

variable "claims_table" {
  type = object({ name = string, arn = string, stream_arn = string })
}

variable "audit_table" {
  type = object({ name = string, arn = string })
}

variable "pds_table" {
  type = object({ name = string, arn = string, stream_arn = string })
}

variable "evidence_bucket" {
  type = object({ id = string, arn = string })
}

variable "audit_queue_arn" {
  description = "Queue of claim ids with an event to record."
  type        = string
}

variable "versions" {
  description = "What is deployed, stamped on every record: the commit, the prompts' fingerprint and the models."
  type        = object({ git_commit = string, prompts_version = string, model_id = string, pds_model_id = string })
}

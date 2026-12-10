variable "prefix" {
  description = "Name prefix for every resource."
  type        = string
}

variable "precheck_visibility_timeout_seconds" {
  description = "How long a claim message stays hidden while the precheck processes it. Keep it at least six times the precheck timeout."
  type        = number
}

variable "screen_visibility_timeout_seconds" {
  description = "How long a claim message stays hidden while the screen processes it. Keep it at least six times the screen timeout."
  type        = number
}

variable "fact_extractor_visibility_timeout_seconds" {
  description = "How long a claim message stays hidden while the fact extractor processes it. Keep it at least six times the fact extractor timeout."
  type        = number
}

variable "coverage_visibility_timeout_seconds" {
  description = "How long a claim message stays hidden while the coverage agent processes it. Keep it at least six times the coverage timeout."
  type        = number
}

variable "exclusions_visibility_timeout_seconds" {
  description = "How long a claim message stays hidden while the exclusion screen processes it. Keep it at least six times the exclusions timeout."
  type        = number
}

variable "exclusions_agent_visibility_timeout_seconds" {
  description = "How long a claim message stays hidden while the exclusions agent processes it. Keep it at least six times the agent's timeout."
  type        = number
}

variable "assessment_visibility_timeout_seconds" {
  description = "How long a claim message stays hidden while a worker processes it. Keep it at least six times the worker timeout."
  type        = number
}

variable "pds_conditions_visibility_timeout_seconds" {
  description = "How long a PDS message stays hidden while the conditions stage splits its exclusions. Keep it at least six times the stage's timeout."
  type        = number
}

variable "max_receive_count" {
  description = "Delivery attempts before a claim message moves to its queue's dead-letter queue."
  type        = number
}

variable "audit_visibility_timeout_seconds" {
  type = number
}

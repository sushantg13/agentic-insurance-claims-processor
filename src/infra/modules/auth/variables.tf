variable "prefix" {
  description = "Name prefix for every resource."
  type        = string
}

variable "allowed_email_domain" {
  description = "The only email domain that may sign up and sign in, for example v2.ai."
  type        = string
}

variable "sender_email" {
  description = "The address one-time codes are sent from. It must be verified in SES."
  type        = string
}

variable "signup_package" {
  description = "The pre sign-up Lambda's zip: its local path and base64 SHA-256."
  type        = object({ path = string, hash = string })
}

variable "log_retention_days" {
  type = number
}

variable "deletion_protection" {
  description = "Protect the user pool from deletion."
  type        = bool
}

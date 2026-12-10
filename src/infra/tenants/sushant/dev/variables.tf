variable "project" {
  type = string
}

variable "env" {
  type = string
}

variable "region" {
  type = string
}

variable "portal_sender_email" {
  description = "The address the portal's sign-in codes come from. Set it in dev.auto.tfvars or TF_VAR_portal_sender_email."
  type        = string
}

variable "git_commit" {
  description = "The commit being deployed, stamped on every audit record: TF_VAR_git_commit=$(git describe --always --dirty)."
  type        = string
  default     = "unknown"
}

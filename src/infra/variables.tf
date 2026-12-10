variable "project" {
  description = "Project name, used as the prefix for every resource name."
  type        = string
}

variable "env" {
  description = "Environment name, for example dev."
  type        = string
}

variable "region" {
  description = "AWS region. Set explicitly; ap-southeast-2 keeps data in Australia."
  type        = string
}

variable "evidence_lock_mode" {
  description = "Object Lock mode for the evidence bucket. GOVERNANCE can be bypassed by an admin; COMPLIANCE cannot be bypassed by anyone, including root."
  type        = string
  default     = "GOVERNANCE"

  validation {
    condition     = contains(["GOVERNANCE", "COMPLIANCE"], var.evidence_lock_mode)
    error_message = "evidence_lock_mode must be GOVERNANCE or COMPLIANCE."
  }
}

variable "evidence_retention_days" {
  description = "Default Object Lock retention for evidence objects. Keep this short in dev: the bucket cannot be deleted while objects are locked."
  type        = number
  default     = 1
}

variable "inbox_retention_days" {
  description = "Days before files dropped in the inbox bucket expire. The evidence bucket holds the permanent copy."
  type        = number
  default     = 30
}

variable "log_retention_days" {
  description = "CloudWatch log retention for the Lambda functions."
  type        = number
  default     = 30
}

variable "intake_timeout_seconds" {
  description = "Timeout for the intake Lambda."
  type        = number
  default     = 30
}

variable "precheck_timeout_seconds" {
  description = "Timeout for the precheck Lambda. The precheck queue's visibility timeout is six times this."
  type        = number
  default     = 30
}

variable "precheck_max_concurrency" {
  description = "Most precheck Lambdas that SQS may run at once. It makes no model calls, so this can be higher than the worker's. Minimum 2."
  type        = number
  default     = 5
}

variable "screen_timeout_seconds" {
  description = "Timeout for the screen Lambda, which waits on one model call. The screen queue's visibility timeout is six times this."
  type        = number
  default     = 60
}

variable "screen_max_concurrency" {
  description = "Most screen Lambdas that SQS may run at once. Each makes a model call, so keep it within the API rate limit. Minimum 2."
  type        = number
  default     = 2
}

variable "fact_extractor_timeout_seconds" {
  description = "Timeout for the fact extractor Lambda, which waits on one long model reply. Its queue's visibility timeout is six times this."
  type        = number
  default     = 300
}

variable "fact_extractor_max_concurrency" {
  description = "Most fact extractor Lambdas that SQS may run at once. Each makes a model call, so keep it within the API rate limit. Minimum 2."
  type        = number
  default     = 2
}

variable "coverage_timeout_seconds" {
  description = "Timeout for the coverage Lambda, whose agent may take up to 20 model turns. Its queue's visibility timeout is six times this."
  type        = number
  default     = 900
}

variable "coverage_max_concurrency" {
  description = "Most coverage Lambdas that SQS may run at once. Each makes many model calls, so keep it within the API rate limit. Minimum 2."
  type        = number
  default     = 2
}

variable "exclusions_timeout_seconds" {
  description = "Timeout for the exclusions Lambda, which waits on one Jev call. Its queue's visibility timeout is six times this."
  type        = number
  default     = 120
}

variable "exclusions_max_concurrency" {
  description = "Most exclusions Lambdas that SQS may run at once. Minimum 2."
  type        = number
  default     = 2
}

variable "exclusions_agent_timeout_seconds" {
  description = "Timeout for the exclusions agent Lambda, which makes one model call per condition and exception. Its queue's visibility timeout is six times this."
  type        = number
  default     = 600
}

variable "exclusions_agent_max_concurrency" {
  description = "Most exclusions agent Lambdas that SQS may run at once. Each makes many model calls, so keep it within the API rate limit. Minimum 2."
  type        = number
  default     = 2
}

variable "jev_secret_name" {
  description = "Secrets Manager secret holding TypeSafe's key as JSON, created by hand before applying."
  type        = string
  default     = "typesafe-jev"
}

variable "jev_secret_field" {
  description = "The field of that secret's JSON that holds the key."
  type        = string
  default     = "insurance-claims-workflow-dev/typesafe-jev"
}

variable "anthropic_model_id" {
  description = "Model the screen, fact extractor, coverage agent and exclusions agent call, as the gateway names it."
  type        = string
  default     = "au.anthropic.claude-sonnet-5"
}

variable "worker_timeout_seconds" {
  description = "Timeout for the worker Lambda, which decides a claim in code. The queue's visibility timeout is six times this."
  type        = number
  default     = 60
}

variable "worker_max_concurrency" {
  description = "Most worker Lambdas that SQS may run at once. Minimum 2."
  type        = number
  default     = 2
}

variable "max_receive_count" {
  description = "Delivery attempts before a claim message moves to its queue's dead-letter queue."
  type        = number
  default     = 3
}

variable "deletion_protection" {
  description = "Turn on DynamoDB deletion protection. Leave off in dev so the stack can be torn down."
  type        = bool
  default     = false
}

variable "pds_model_id" {
  description = "Model the PDS bundler asks to describe each concept of a new PDS, as the gateway names it."
  type        = string
  default     = "au.anthropic.claude-opus-5"
}

variable "pds_conditions_timeout_seconds" {
  description = "Timeout for the PDS conditions Lambda, which splits every exclusion of a PDS, several at a time. Its queue's visibility timeout is six times this."
  type        = number
  default     = 900
}

variable "pds_bundler_timeout_seconds" {
  description = "Timeout for the PDS bundler Lambda, which makes one long model call per PDS."
  type        = number
  default     = 900
}

variable "allowed_email_domain" {
  description = "The only email domain that may sign up to and use the claims portal."
  type        = string
  default     = "v2.ai"
}

variable "portal_sender_email" {
  description = "The address the portal's one-time sign-in codes come from. Applying sends it an SES verification link."
  type        = string
}

variable "portal_local_origins" {
  description = "Page addresses besides the portal's own that may upload, such as scripts/ui.sh's. Empty in production."
  type        = list(string)
  default     = ["http://127.0.0.1:5174"]
}

variable "audit_timeout_seconds" {
  description = "Timeout for the audit Lambda. The audit queue's visibility timeout is six times this."
  type        = number
  default     = 60
}

variable "git_commit" {
  description = "The commit being deployed, stamped on every audit record. Set it on apply: TF_VAR_git_commit=$(git rev-parse HEAD)."
  type        = string
  default     = "unknown"
}

variable "repo_url" {
  description = "The repository's web address, for the code links on the portal's developer pages."
  type        = string
  default     = "https://github.com/sushantg13/agentic-insurance-claims-processor"
}

variable "model_prices" {
  description = "US dollars per million tokens by model id (matched by substring), for the cost shown per step. Empty uses Anthropic's list prices; set Bedrock's for your region."
  type        = map(object({ input = number, output = number, cache_read = number, cache_write = number }))
  default     = {}
}

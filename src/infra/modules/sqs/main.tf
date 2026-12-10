# Newly lodged claims waiting for the precheck. Messages carry only the claim id.
resource "aws_sqs_queue" "precheck" {
  name                       = "${var.prefix}-precheck"
  visibility_timeout_seconds = var.precheck_visibility_timeout_seconds
  message_retention_seconds  = 345600
  sqs_managed_sse_enabled    = true

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.precheck_dlq.arn
    maxReceiveCount     = var.max_receive_count
  })
}

resource "aws_sqs_queue" "precheck_dlq" {
  name                      = "${var.prefix}-precheck-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

# Prechecked claims waiting for the injection screen. Messages carry only the claim id.
resource "aws_sqs_queue" "screen" {
  name                       = "${var.prefix}-screen"
  visibility_timeout_seconds = var.screen_visibility_timeout_seconds
  message_retention_seconds  = 345600
  sqs_managed_sse_enabled    = true

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.screen_dlq.arn
    maxReceiveCount     = var.max_receive_count
  })
}

resource "aws_sqs_queue" "screen_dlq" {
  name                      = "${var.prefix}-screen-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

# Screened claims waiting for the fact extractor. Messages carry only the claim id.
resource "aws_sqs_queue" "fact_extractor" {
  name                       = "${var.prefix}-fact-extractor"
  visibility_timeout_seconds = var.fact_extractor_visibility_timeout_seconds
  message_retention_seconds  = 345600
  sqs_managed_sse_enabled    = true

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.fact_extractor_dlq.arn
    maxReceiveCount     = var.max_receive_count
  })
}

resource "aws_sqs_queue" "fact_extractor_dlq" {
  name                      = "${var.prefix}-fact-extractor-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

# Claims with a fact sheet, waiting for the coverage agent. Messages carry only the claim id.
resource "aws_sqs_queue" "coverage" {
  name                       = "${var.prefix}-coverage"
  visibility_timeout_seconds = var.coverage_visibility_timeout_seconds
  message_retention_seconds  = 345600
  sqs_managed_sse_enabled    = true

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.coverage_dlq.arn
    maxReceiveCount     = var.max_receive_count
  })
}

resource "aws_sqs_queue" "coverage_dlq" {
  name                      = "${var.prefix}-coverage-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

# Covered claims, waiting for the exclusion screen. Messages carry only the claim id.
resource "aws_sqs_queue" "exclusions" {
  name                       = "${var.prefix}-exclusions"
  visibility_timeout_seconds = var.exclusions_visibility_timeout_seconds
  message_retention_seconds  = 345600
  sqs_managed_sse_enabled    = true

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.exclusions_dlq.arn
    maxReceiveCount     = var.max_receive_count
  })
}

resource "aws_sqs_queue" "exclusions_dlq" {
  name                      = "${var.prefix}-exclusions-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

# Claims whose exclusions Jev screened, waiting for the exclusions agent. Messages carry only the claim id.
resource "aws_sqs_queue" "exclusions_agent" {
  name                       = "${var.prefix}-exclusions-agent"
  visibility_timeout_seconds = var.exclusions_agent_visibility_timeout_seconds
  message_retention_seconds  = 345600
  sqs_managed_sse_enabled    = true

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.exclusions_agent_dlq.arn
    maxReceiveCount     = var.max_receive_count
  })
}

resource "aws_sqs_queue" "exclusions_agent_dlq" {
  name                      = "${var.prefix}-exclusions-agent-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

# Claims ready for the decision: exclusions judged, no cover, or coverage needing review. Messages carry only the claim id.
resource "aws_sqs_queue" "assessment" {
  name                       = "${var.prefix}-assessment"
  visibility_timeout_seconds = var.assessment_visibility_timeout_seconds
  message_retention_seconds  = 345600
  sqs_managed_sse_enabled    = true

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.assessment_dlq.arn
    maxReceiveCount     = var.max_receive_count
  })
}

resource "aws_sqs_queue" "assessment_dlq" {
  name                      = "${var.prefix}-assessment-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue" "audit" {
  name                       = "${var.prefix}-audit"
  visibility_timeout_seconds = var.audit_visibility_timeout_seconds
  message_retention_seconds  = 345600
  sqs_managed_sse_enabled    = true

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.audit_dlq.arn
    maxReceiveCount     = var.max_receive_count
  })
}

resource "aws_sqs_queue" "audit_dlq" {
  name                      = "${var.prefix}-audit-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

# Intake invocations that still fail after Lambda's async retries.
resource "aws_sqs_queue" "intake_failures" {
  name                      = "${var.prefix}-intake-failures"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

# Bundled PDSs waiting for the conditions stage. Messages carry only the pds id.
resource "aws_sqs_queue" "pds_conditions" {
  name                       = "${var.prefix}-pds-conditions"
  visibility_timeout_seconds = var.pds_conditions_visibility_timeout_seconds
  message_retention_seconds  = 345600
  sqs_managed_sse_enabled    = true

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.pds_conditions_dlq.arn
    maxReceiveCount     = var.max_receive_count
  })
}

resource "aws_sqs_queue" "pds_conditions_dlq" {
  name                      = "${var.prefix}-pds-conditions-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

# PDS upload events the bundler failed on after Lambda's retries, kept for inspection.
resource "aws_sqs_queue" "pds_bundler_failures" {
  name                      = "${var.prefix}-pds-bundler-failures"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

# Stream records any pipe could not deliver to its queue.
resource "aws_sqs_queue" "pipe_dlq" {
  name                      = "${var.prefix}-pipe-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

# Audit: takes claim ids off the audit queue and records each event the claim has reached (decided,
# routed, reviewed) once: as locked JSON in the evidence bucket and as an item in the audit table.

resource "aws_cloudwatch_log_group" "this" {
  name              = "/aws/lambda/${var.prefix}-audit"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "this" {
  function_name    = "${var.prefix}-audit"
  role             = aws_iam_role.this.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "audit.handler.handler"
  filename         = var.package.path
  source_code_hash = var.package.hash
  timeout          = var.timeout_seconds
  memory_size      = 256

  environment {
    variables = {
      CLAIMS_TABLE    = var.claims_table.name
      AUDIT_TABLE     = var.audit_table.name
      PDS_TABLE       = var.pds_table.name
      EVIDENCE_BUCKET = var.evidence_bucket.id
      GIT_COMMIT      = var.versions.git_commit
      PROMPTS_VERSION = var.versions.prompts_version
      MODEL_ID        = var.versions.model_id
      PDS_MODEL_ID    = var.versions.pds_model_id
    }
  }

  depends_on = [aws_cloudwatch_log_group.this, aws_iam_role_policy.this]
}

# --- Trigger: SQS delivers one claim id per invocation ---

resource "aws_lambda_event_source_mapping" "audit" {
  event_source_arn        = var.audit_queue_arn
  function_name           = aws_lambda_function.this.arn
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = 2
  }
}

# --- Permissions: every statement names its resources ---

resource "aws_iam_role" "this" {
  name               = "${var.prefix}-audit"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

data "aws_iam_policy_document" "assume" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role_policy" "this" {
  name   = "audit"
  role   = aws_iam_role.this.id
  policy = data.aws_iam_policy_document.permissions.json
}

data "aws_iam_policy_document" "permissions" {
  statement {
    sid       = "WriteOwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.this.arn}:*"]
  }

  statement {
    sid = "ConsumeAuditQueue"
    actions = [
      "sqs:ReceiveMessage",
      "sqs:DeleteMessage",
      "sqs:ChangeMessageVisibility",
      "sqs:GetQueueAttributes",
    ]
    resources = [var.audit_queue_arn]
  }

  statement {
    sid       = "ReadClaimsAndPds"
    actions   = ["dynamodb:GetItem"]
    resources = [var.claims_table.arn, var.pds_table.arn]
  }

  # Adds records only: no UpdateItem or DeleteItem, here or in any other role.
  statement {
    sid       = "AppendAuditRecords"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem"]
    resources = [var.audit_table.arn]
  }

  statement {
    sid       = "StoreLockedAuditCopies"
    actions   = ["s3:PutObject"]
    resources = ["${var.evidence_bucket.arn}/claims/*/audit/*"]
  }
}

# Exclusions agent: takes claim ids off its queue and judges the exclusions Jev flagged, one
# condition per model call, from the PDS's catalogue and conditions. The verdicts go on the
# claim; every call goes to the evidence bucket. A judged claim is then passed on to the decision.

resource "aws_cloudwatch_log_group" "this" {
  name              = "/aws/lambda/${var.prefix}-exclusions-agent"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "this" {
  function_name    = "${var.prefix}-exclusions-agent"
  role             = aws_iam_role.this.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "exclusions_agent.handler.handler"
  filename         = var.package.path
  source_code_hash = var.package.hash
  layers           = [var.anthropic_layer_arn]
  timeout          = var.timeout_seconds
  memory_size      = 256

  environment {
    variables = {
      CLAIMS_TABLE       = var.claims_table.name
      EVIDENCE_BUCKET    = var.evidence_bucket.id
      KNOWLEDGE_BUCKET   = var.knowledge_bucket.id
      ANTHROPIC_MODEL_ID = var.anthropic_model_id
      # Only the secret's ARN: the key and base URL are fetched at run time.
      ANTHROPIC_SECRET_ARN = var.anthropic_secret_arn
    }
  }

  depends_on = [aws_cloudwatch_log_group.this, aws_iam_role_policy.this]
}

# --- Trigger: SQS delivers one claim id per invocation ---

resource "aws_lambda_event_source_mapping" "exclusions_agent" {
  event_source_arn        = var.exclusions_agent_queue_arn
  function_name           = aws_lambda_function.this.arn
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = var.max_concurrency
  }
}

# --- Permissions: every statement names its resources ---

resource "aws_iam_role" "this" {
  name               = "${var.prefix}-exclusions-agent"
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
  name   = "exclusions_agent"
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
    sid = "ConsumeExclusionsAgentQueue"
    actions = [
      "sqs:ReceiveMessage",
      "sqs:DeleteMessage",
      "sqs:ChangeMessageVisibility",
      "sqs:GetQueueAttributes",
    ]
    resources = [var.exclusions_agent_queue_arn]
  }

  # Only each PDS's derived files: the exclusion catalogue and the conditions.
  statement {
    sid       = "ReadPdsDerived"
    actions   = ["s3:GetObject"]
    resources = ["${var.knowledge_bucket.arn}/*/derived/*"]
  }

  # Listing finds the newest conditions version, derived/conditions/vN.json. Listing only that folder.
  statement {
    sid       = "ListConditionVersions"
    actions   = ["s3:ListBucket"]
    resources = [var.knowledge_bucket.arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["*/derived/conditions/"]
    }
  }

  statement {
    sid       = "WriteTrace"
    actions   = ["s3:PutObject"]
    resources = ["${var.evidence_bucket.arn}/claims/*/assessment/*"]
  }

  statement {
    sid       = "ReadAndUpdateClaim"
    actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
    resources = [var.claims_table.arn]
  }

  statement {
    sid       = "ReadAnthropicKey"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [var.anthropic_secret_arn]
  }
}

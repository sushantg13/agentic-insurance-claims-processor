# PDS conditions: takes pds ids off its queue and splits every exclusion of the PDS into the
# conditions the exclusions agent judges, several model calls at a time. Each split, and then the
# whole set, goes to the derived bucket; the PDS is then marked READY in the pds table.

resource "aws_cloudwatch_log_group" "this" {
  name              = "/aws/lambda/${var.prefix}-pds-conditions"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "this" {
  function_name    = "${var.prefix}-pds-conditions"
  role             = aws_iam_role.this.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "pds_conditions.handler.handler"
  filename         = var.package.path
  source_code_hash = var.package.hash
  layers           = [var.anthropic_layer_arn]
  timeout          = var.timeout_seconds
  memory_size      = 512

  environment {
    variables = {
      PDS_TABLE          = var.pds_table.name
      DERIVED_BUCKET     = var.derived_bucket.id
      ANTHROPIC_MODEL_ID = var.anthropic_model_id
      SPLIT_WORKERS      = var.split_workers
      # Only the secret's ARN: the key and base URL are fetched at run time.
      ANTHROPIC_SECRET_ARN = var.anthropic_secret_arn
    }
  }

  depends_on = [aws_cloudwatch_log_group.this, aws_iam_role_policy.this]
}

# --- Trigger: SQS delivers one pds id per invocation ---

resource "aws_lambda_event_source_mapping" "pds_conditions" {
  event_source_arn        = var.pds_conditions_queue_arn
  function_name           = aws_lambda_function.this.arn
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = 2
  }
}

# --- Permissions: every statement names its resources ---

resource "aws_iam_role" "this" {
  name               = "${var.prefix}-pds-conditions"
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
  name   = "pds_conditions"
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
    sid = "ConsumePdsConditionsQueue"
    actions = [
      "sqs:ReceiveMessage",
      "sqs:DeleteMessage",
      "sqs:ChangeMessageVisibility",
      "sqs:GetQueueAttributes",
    ]
    resources = [var.pds_conditions_queue_arn]
  }

  # Reads each PDS's catalogue and saved splits; writes splits and conditions, once each.
  statement {
    sid       = "ReadAndWriteDerived"
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${var.derived_bucket.arn}/*"]
  }

  # Listing finds the splits a previous attempt saved.
  statement {
    sid       = "ListSavedSplits"
    actions   = ["s3:ListBucket"]
    resources = [var.derived_bucket.arn]
  }

  statement {
    sid       = "ReadAndUpdatePds"
    actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
    resources = [var.pds_table.arn]
  }

  statement {
    sid       = "ReadAnthropicKey"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [var.anthropic_secret_arn]
  }
}

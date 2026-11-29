# Screen: takes claim ids off the screen queue, checks the claimant's free text
# for prompt injection, and asks Claude for a verdict. Every screened claim
# becomes SCREENED, which the stream then passes on to the assessment queue.

resource "aws_cloudwatch_log_group" "this" {
  name              = "/aws/lambda/${var.prefix}-screen"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "this" {
  function_name    = "${var.prefix}-screen"
  role             = aws_iam_role.this.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "screen.handler.handler"
  filename         = var.package.path
  source_code_hash = var.package.hash
  layers           = [var.anthropic_layer_arn]
  timeout          = var.timeout_seconds
  memory_size      = 256

  environment {
    variables = {
      CLAIMS_TABLE       = var.claims_table.name
      ANTHROPIC_MODEL_ID = var.anthropic_model_id
      # Only the secret's ARN: the key and base URL are fetched at run time.
      ANTHROPIC_SECRET_ARN = var.anthropic_secret_arn
    }
  }

  depends_on = [aws_cloudwatch_log_group.this, aws_iam_role_policy.this]
}

# --- Trigger: SQS delivers one claim id per invocation ---

resource "aws_lambda_event_source_mapping" "screen" {
  event_source_arn        = var.screen_queue_arn
  function_name           = aws_lambda_function.this.arn
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = var.max_concurrency
  }
}

# --- Permissions: every statement names its resources ---

resource "aws_iam_role" "this" {
  name               = "${var.prefix}-screen"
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
  name   = "screen"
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
    sid = "ConsumeScreenQueue"
    actions = [
      "sqs:ReceiveMessage",
      "sqs:DeleteMessage",
      "sqs:ChangeMessageVisibility",
      "sqs:GetQueueAttributes",
    ]
    resources = [var.screen_queue_arn]
  }

  statement {
    sid       = "ReadEvidence"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${var.evidence_bucket.arn}/claims/*"]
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

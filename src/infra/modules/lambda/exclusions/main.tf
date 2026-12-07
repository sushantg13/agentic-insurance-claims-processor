# Exclusions: takes claim ids off its queue, checks the cover's waiting period in code and
# screens the exclusions with Jev in one call. The result goes on the claim; Jev's exact
# request and response go to the evidence bucket. Makes no Claude call, so needs no layer.

resource "aws_cloudwatch_log_group" "this" {
  name              = "/aws/lambda/${var.prefix}-exclusions"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "this" {
  function_name    = "${var.prefix}-exclusions"
  role             = aws_iam_role.this.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "exclusions.handler.handler"
  filename         = var.package.path
  source_code_hash = var.package.hash
  timeout          = var.timeout_seconds
  memory_size      = 256

  environment {
    variables = {
      CLAIMS_TABLE     = var.claims_table.name
      EVIDENCE_BUCKET  = var.evidence_bucket.id
      KNOWLEDGE_BUCKET = var.knowledge_bucket.id
      # Only the secret's ARN and the field holding the key: the key is fetched at run time.
      JEV_SECRET_ARN   = var.jev_secret_arn
      JEV_SECRET_FIELD = var.jev_secret_field
    }
  }

  depends_on = [aws_cloudwatch_log_group.this, aws_iam_role_policy.this]
}

# --- Trigger: SQS delivers one claim id per invocation ---

resource "aws_lambda_event_source_mapping" "exclusions" {
  event_source_arn        = var.exclusions_queue_arn
  function_name           = aws_lambda_function.this.arn
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = var.max_concurrency
  }
}

# --- Permissions: every statement names its resources ---

resource "aws_iam_role" "this" {
  name               = "${var.prefix}-exclusions"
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
  name   = "exclusions"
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
    sid = "ConsumeExclusionsQueue"
    actions = [
      "sqs:ReceiveMessage",
      "sqs:DeleteMessage",
      "sqs:ChangeMessageVisibility",
      "sqs:GetQueueAttributes",
    ]
    resources = [var.exclusions_queue_arn]
  }

  statement {
    sid       = "ReadCatalogue"
    actions   = ["s3:GetObject"]
    resources = ["${var.knowledge_bucket.arn}/*/derived/exclusions.json"]
  }

  statement {
    sid       = "ReadEvidence"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${var.evidence_bucket.arn}/claims/*"]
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
    sid       = "ReadJevKey"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [var.jev_secret_arn]
  }
}

# PDS bundler: an upload to the PDS sources bucket triggers this function, which checks the PDS,
# has the model describe each concept, builds its OKF bundle in code, publishes it to the
# knowledge bucket and its exclusion catalogue to the derived bucket, and records it in the pds table.

resource "aws_cloudwatch_log_group" "this" {
  name              = "/aws/lambda/${var.prefix}-pds-bundler"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "this" {
  function_name    = "${var.prefix}-pds-bundler"
  role             = aws_iam_role.this.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "pds_bundler.handler.handler"
  filename         = var.package.path
  source_code_hash = var.package.hash
  layers           = [var.anthropic_layer_arn]
  timeout          = var.timeout_seconds
  memory_size      = 512

  # The bundle is built in /tmp before it is checked and uploaded.
  ephemeral_storage {
    size = 1024
  }

  environment {
    variables = {
      PDS_TABLE          = var.pds_table.name
      KNOWLEDGE_BUCKET   = var.knowledge_bucket.id
      DERIVED_BUCKET     = var.derived_bucket.id
      ANTHROPIC_MODEL_ID = var.anthropic_model_id
      # Only the secret's ARN: the key and base URL are fetched at run time.
      ANTHROPIC_SECRET_ARN = var.anthropic_secret_arn
    }
  }

  depends_on = [aws_cloudwatch_log_group.this, aws_iam_role_policy.this]
}

# --- Trigger: S3 calls the function for every .md upload to the PDS sources bucket ---

resource "aws_lambda_permission" "pds_sources" {
  statement_id   = "AllowPdsSourcesBucketInvoke"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.this.function_name
  principal      = "s3.amazonaws.com"
  source_arn     = var.pds_sources_bucket.arn
  source_account = var.account_id
}

resource "aws_s3_bucket_notification" "pds_sources" {
  bucket = var.pds_sources_bucket.id

  lambda_function {
    lambda_function_arn = aws_lambda_function.this.arn
    events              = ["s3:ObjectCreated:*"]
    filter_suffix       = ".md"
  }

  depends_on = [aws_lambda_permission.pds_sources]
}

# S3 invokes asynchronously. After two retries, the failed event goes to a queue.
resource "aws_lambda_function_event_invoke_config" "this" {
  function_name                = aws_lambda_function.this.function_name
  maximum_retry_attempts       = 2
  maximum_event_age_in_seconds = 3600

  destination_config {
    on_failure {
      destination = var.failure_queue_arn
    }
  }
}

# --- Permissions: every statement names its resources ---

resource "aws_iam_role" "this" {
  name               = "${var.prefix}-pds-bundler"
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
  name   = "pds_bundler"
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
    sid       = "ReadPdsSources"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${var.pds_sources_bucket.arn}/*"]
  }

  # Write-once uploads; reading back an existing file's fingerprint lets an interrupted upload finish.
  statement {
    sid       = "PublishBundles"
    actions   = ["s3:PutObject", "s3:GetObject"]
    resources = ["${var.knowledge_bucket.arn}/*", "${var.derived_bucket.arn}/*"]
  }

  # Listing tells a PDS already published another way from one this stage started.
  statement {
    sid       = "FindPublishedPds"
    actions   = ["s3:ListBucket"]
    resources = [var.knowledge_bucket.arn]
  }

  statement {
    sid       = "RecordPds"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]
    resources = [var.pds_table.arn]
  }

  statement {
    sid       = "ReadAnthropicKey"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [var.anthropic_secret_arn]
  }

  statement {
    sid       = "SendFailedEvents"
    actions   = ["sqs:SendMessage"]
    resources = [var.failure_queue_arn]
  }
}

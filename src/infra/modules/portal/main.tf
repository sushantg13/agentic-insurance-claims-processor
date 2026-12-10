# Portal: the claims web page and its API, on one HTTPS address.
#
#   browser ──https──▶ CloudFront ──/api/*──▶ API Gateway (JWT authorizer) ──▶ portal API Lambda
#                                 └──other──▶ private S3 bucket (the built web page)
#
# CloudFront's default *.cloudfront.net address gives TLS without a custom domain. The page and the
# API share that address, so the browser needs no CORS. API Gateway refuses any request without a
# valid Cognito ID token; the Lambda then checks the email's domain again.

locals {
  content_types = {
    html  = "text/html; charset=utf-8"
    js    = "text/javascript"
    css   = "text/css"
    json  = "application/json"
    svg   = "image/svg+xml"
    png   = "image/png"
    ico   = "image/x-icon"
    woff2 = "font/woff2"
  }
  web_files = fileset(var.web_dist_dir, "**")
}

# --- API Lambda ---

resource "aws_cloudwatch_log_group" "api" {
  name              = "/aws/lambda/${var.prefix}-portal-api"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "api" {
  function_name    = "${var.prefix}-portal-api"
  role             = aws_iam_role.api.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "claims_ui.lambda_handler.handler"
  filename         = var.api_package.path
  source_code_hash = var.api_package.hash
  layers           = [var.web_layer_arn]
  timeout          = 29   # API Gateway gives up at 30 seconds
  memory_size      = 1024 # more memory is more CPU: a PDS's PDF builds in about a second

  environment {
    variables = {
      CLAIMS_TABLE         = var.claims_table.name
      EVIDENCE_BUCKET      = var.evidence_bucket.id
      KNOWLEDGE_BUCKET     = var.knowledge_bucket.id
      LOG_GROUPS           = jsonencode(var.log_groups)
      DLQ_URLS             = jsonencode(var.dead_letter_queues)
      PIPE_PREFIX          = "${var.prefix}-"
      PDS_TABLE            = var.pds_table.name
      PDS_SOURCES_BUCKET   = var.pds_sources_bucket.id
      INBOX_BUCKET         = var.inbox_bucket.id
      INTAKE_LOG_TABLE     = var.intake_log_table.name
      AUDIT_TABLE          = var.audit_table.name
      ALLOWED_EMAIL_DOMAIN = var.allowed_email_domain
      PROJECT              = var.project
      ENV                  = var.env
      RESOURCE_PREFIX      = var.prefix
      REPO_URL             = var.repo_url
      MODEL_PRICES         = length(var.model_prices) > 0 ? jsonencode(var.model_prices) : ""
    }
  }

  depends_on = [aws_cloudwatch_log_group.api, aws_iam_role_policy.api]
}

resource "aws_iam_role" "api" {
  name               = "${var.prefix}-portal-api"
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

resource "aws_iam_role_policy" "api" {
  name   = "portal-api"
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.api.json
}

# The API reads, records assessors' reviews on claims, and signs upload links. A link can only do
# what this role may, so the two PutObject statements below are all the uploads it can make.
data "aws_iam_policy_document" "api" {
  statement {
    sid       = "WriteOwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.api.arn}:*"]
  }

  statement {
    sid       = "ReadClaims"
    actions   = ["dynamodb:Scan", "dynamodb:GetItem"]
    resources = [var.claims_table.arn]
  }

  statement {
    sid       = "ListEvidence"
    actions   = ["s3:ListBucket"]
    resources = [var.evidence_bucket.arn]
  }

  statement {
    sid       = "ReadEvidenceAndPds"
    actions   = ["s3:GetObject"]
    resources = ["${var.evidence_bucket.arn}/claims/*", "${var.knowledge_bucket.arn}/*"]
  }

  # An assessor's review (Agree or Override) is one conditional update of these attributes only.
  statement {
    sid       = "RecordReviews"
    actions   = ["dynamodb:UpdateItem"]
    resources = [var.claims_table.arn]

    condition {
      test     = "ForAllValues:StringEquals"
      variable = "dynamodb:Attributes"
      values   = ["claim_id", "status", "decision", "review", "final_determination", "communication", "updated_at"]
    }

    condition {
      test     = "StringEqualsIfExists"
      variable = "dynamodb:ReturnValues"
      values   = ["NONE"]
    }
  }

  # The developer view's resource list: what this deployment tagged. The API offers no narrower resource.
  statement {
    sid       = "ListTaggedResources"
    actions   = ["tag:GetResources"]
    resources = ["*"]
  }

  statement {
    sid       = "ReadAuditTrail"
    actions   = ["dynamodb:Query", "dynamodb:GetItem"]
    resources = [var.audit_table.arn, "${var.audit_table.arn}/index/*"]
  }

  statement {
    sid       = "ReadPdsAndIntakeLog"
    actions   = ["dynamodb:Scan", "dynamodb:GetItem"]
    resources = [var.pds_table.arn, var.intake_log_table.arn]
  }

  # The PDS's Markdown, by the exact version ingestion recorded, for its PDF.
  statement {
    sid       = "ReadPdsSources"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${var.pds_sources_bucket.arn}/home/*", "${var.pds_sources_bucket.arn}/motor/*"]
  }

  # Upload links: a PDS's Markdown into its product's folder, which starts ingestion.
  statement {
    sid       = "UploadPds"
    actions   = ["s3:PutObject"]
    resources = ["${var.pds_sources_bucket.arn}/home/*.md", "${var.pds_sources_bucket.arn}/motor/*.md"]
  }

  # Upload links: a claim's files into the inbox's portal folder, which starts intake.
  statement {
    sid       = "UploadClaims"
    actions   = ["s3:PutObject"]
    resources = ["${var.inbox_bucket.arn}/portal/*"]
  }

  statement {
    sid       = "ReadPipelineLogs"
    actions   = ["logs:FilterLogEvents"]
    resources = [for group in values(var.log_groups) : "arn:aws:logs:${var.region}:${var.account_id}:log-group:${group}:*"]
  }

  statement {
    sid       = "CountDeadLetters"
    actions   = ["sqs:GetQueueAttributes"]
    resources = values(var.dead_letter_queue_arns)
  }

  # ListPipes has no resource-level permissions, so it can only be granted on "*". It returns
  # names and states only; reading a pipe's settings (DescribePipe) is not granted.
  statement {
    sid       = "ListPipeStates"
    actions   = ["pipes:ListPipes"]
    resources = ["*"]
  }
}

# --- Uploads: the browser posts files straight to these two buckets with signed links ---

resource "aws_s3_bucket_cors_configuration" "uploads" {
  for_each = { inbox = var.inbox_bucket.id, pds_sources = var.pds_sources_bucket.id }

  bucket = each.value

  cors_rule {
    allowed_methods = ["POST"]
    allowed_origins = concat(["https://${aws_cloudfront_distribution.this.domain_name}"], var.local_origins)
    allowed_headers = ["*"]
    max_age_seconds = 3000
  }
}

# --- HTTP API: every route needs a valid Cognito ID token ---

resource "aws_apigatewayv2_api" "this" {
  name          = "${var.prefix}-portal"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_authorizer" "cognito" {
  api_id           = aws_apigatewayv2_api.this.id
  name             = "cognito"
  authorizer_type  = "JWT"
  identity_sources = ["$request.header.Authorization"]

  jwt_configuration {
    issuer   = var.cognito_issuer
    audience = [var.cognito_client_id]
  }
}

resource "aws_apigatewayv2_integration" "api" {
  api_id                 = aws_apigatewayv2_api.this.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.api.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "api" {
  api_id             = aws_apigatewayv2_api.this.id
  route_key          = "ANY /api/{proxy+}"
  target             = "integrations/${aws_apigatewayv2_integration.api.id}"
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito.id
}

resource "aws_cloudwatch_log_group" "access" {
  name              = "/aws/apigateway/${var.prefix}-portal"
  retention_in_days = var.log_retention_days
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.this.id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    throttling_burst_limit = 50
    throttling_rate_limit  = 20
  }

  # Who called what and the answer; the email is not logged, only the token's subject.
  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.access.arn
    format = jsonencode({
      requestId = "$context.requestId"
      at        = "$context.requestTime"
      method    = "$context.httpMethod"
      path      = "$context.path"
      status    = "$context.status"
      user      = "$context.authorizer.claims.sub"
      error     = "$context.authorizer.error"
      latencyMs = "$context.responseLatency"
    })
  }
}

resource "aws_lambda_permission" "api_gateway" {
  statement_id  = "AllowApiGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.this.execution_arn}/*/*/api/*"
}

# --- Web page bucket: private, read only by this CloudFront distribution ---

resource "aws_s3_bucket" "web" {
  bucket        = "${var.prefix}-portal-web-${var.account_id}"
  force_destroy = true # holds only the built page, which the next apply uploads again
}

resource "aws_s3_bucket_public_access_block" "web" {
  bucket                  = aws_s3_bucket.web.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "web" {
  bucket = aws_s3_bucket.web.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "web" {
  bucket = aws_s3_bucket.web.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_policy" "web" {
  bucket     = aws_s3_bucket.web.id
  policy     = data.aws_iam_policy_document.web.json
  depends_on = [aws_s3_bucket_public_access_block.web]
}

data "aws_iam_policy_document" "web" {
  statement {
    sid       = "CloudFrontReads"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.web.arn}/*"]

    principals {
      type        = "Service"
      identifiers = ["cloudfront.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "AWS:SourceArn"
      values   = [aws_cloudfront_distribution.this.arn]
    }
  }

  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.web.arn, "${aws_s3_bucket.web.arn}/*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

# The built page (npm run build in src/ui/web), uploaded file by file.
resource "aws_s3_object" "web" {
  for_each = local.web_files

  bucket       = aws_s3_bucket.web.id
  key          = each.value
  source       = "${var.web_dist_dir}/${each.value}"
  etag         = filemd5("${var.web_dist_dir}/${each.value}")
  content_type = lookup(local.content_types, reverse(split(".", each.value))[0], "application/octet-stream")
  # index.html and config.json change in place; the hashed assets never do.
  cache_control = startswith(each.value, "assets/") ? "public, max-age=31536000, immutable" : "no-cache"
}

# What the page needs to sign in, read at start-up. None of it is secret.
resource "aws_s3_object" "config" {
  bucket        = aws_s3_bucket.web.id
  key           = "config.json"
  content_type  = "application/json"
  cache_control = "no-cache"
  content = jsonencode({
    region             = var.region
    userPoolClientId   = var.cognito_client_id
    allowedEmailDomain = var.allowed_email_domain
  })

  lifecycle {
    precondition {
      condition     = contains(local.web_files, "index.html")
      error_message = "Build the web page first: npm --prefix src/ui/web run build"
    }
  }
}

# --- CloudFront ---

resource "aws_cloudfront_origin_access_control" "web" {
  name                              = "${var.prefix}-portal-web"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

# AWS-managed policies, looked up by name.
data "aws_cloudfront_cache_policy" "optimized" {
  name = "Managed-CachingOptimized"
}

data "aws_cloudfront_cache_policy" "disabled" {
  name = "Managed-CachingDisabled"
}

data "aws_cloudfront_origin_request_policy" "all_but_host" {
  name = "Managed-AllViewerExceptHostHeader"
}

data "aws_cloudfront_response_headers_policy" "security" {
  name = "Managed-SecurityHeadersPolicy"
}

resource "aws_cloudfront_distribution" "this" {
  enabled             = true
  comment             = "${var.prefix} claims portal"
  default_root_object = "index.html"
  price_class         = "PriceClass_All" # includes the Sydney edge
  http_version        = "http2and3"

  origin {
    origin_id                = "web"
    domain_name              = aws_s3_bucket.web.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.web.id
  }

  origin {
    origin_id   = "api"
    domain_name = replace(aws_apigatewayv2_api.this.api_endpoint, "https://", "")

    custom_origin_config {
      http_port              = 80
      https_port             = 443
      origin_protocol_policy = "https-only"
      origin_ssl_protocols   = ["TLSv1.2"]
    }
  }

  default_cache_behavior {
    target_origin_id           = "web"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = data.aws_cloudfront_cache_policy.optimized.id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security.id
  }

  # The API is never cached, and the Authorization header goes through to API Gateway.
  ordered_cache_behavior {
    path_pattern               = "/api/*"
    target_origin_id           = "api"
    viewer_protocol_policy     = "https-only"
    allowed_methods            = ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = data.aws_cloudfront_cache_policy.disabled.id
    origin_request_policy_id   = data.aws_cloudfront_origin_request_policy.all_but_host.id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security.id
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
  }
}

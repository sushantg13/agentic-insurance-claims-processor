# Auth: who may sign in to the claims portal.
#
# A Cognito user pool with passwordless sign-in: a person enters their email and Cognito emails a
# one-time code. Anyone may sign up, but only with an address on the allowed domain (the pre sign-up
# Lambda refuses the rest), and only someone who can read that inbox gets the code to finish.
#
# Cognito sends one-time codes only through Amazon SES, so the pool sends from an SES identity.
# While the account's SES is in the sandbox, SES delivers only to verified addresses (see README).

# --- Email: the address codes are sent from ---

# Applying this sends a verification link to the address; SES won't send from it until clicked.
resource "aws_ses_email_identity" "sender" {
  email = var.sender_email
}

# --- Pre sign-up trigger: refuses any email not on the allowed domain ---

resource "aws_cloudwatch_log_group" "signup" {
  name              = "/aws/lambda/${var.prefix}-portal-signup"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "signup" {
  function_name    = "${var.prefix}-portal-signup"
  role             = aws_iam_role.signup.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "portal_signup.handler.handler"
  filename         = var.signup_package.path
  source_code_hash = var.signup_package.hash
  timeout          = 5
  memory_size      = 128

  environment {
    variables = {
      ALLOWED_EMAIL_DOMAIN = var.allowed_email_domain
    }
  }

  depends_on = [aws_cloudwatch_log_group.signup, aws_iam_role_policy.signup]
}

resource "aws_lambda_permission" "cognito" {
  statement_id  = "AllowCognitoPreSignUp"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.signup.function_name
  principal     = "cognito-idp.amazonaws.com"
  source_arn    = aws_cognito_user_pool.this.arn
}

resource "aws_iam_role" "signup" {
  name               = "${var.prefix}-portal-signup"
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

resource "aws_iam_role_policy" "signup" {
  name   = "portal-signup"
  role   = aws_iam_role.signup.id
  policy = data.aws_iam_policy_document.signup.json
}

data "aws_iam_policy_document" "signup" {
  statement {
    sid       = "WriteOwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.signup.arn}:*"]
  }
}

# --- User pool ---

resource "aws_cognito_user_pool" "this" {
  name = "${var.prefix}-portal"

  # One-time email codes need the Essentials plan.
  user_pool_tier      = "ESSENTIALS"
  deletion_protection = var.deletion_protection ? "ACTIVE" : "INACTIVE"

  # The email is the username, and Cognito verifies it by emailing a code.
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]

  username_configuration {
    case_sensitive = false
  }

  # Users sign in with an emailed code. PASSWORD stays listed because Cognito requires it, but
  # nobody has a password: sign-up sends none, and the app client offers only the code.
  sign_in_policy {
    allowed_first_auth_factors = ["EMAIL_OTP", "PASSWORD"]
  }

  admin_create_user_config {
    allow_admin_create_user_only = false
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }

  email_configuration {
    email_sending_account = "DEVELOPER"
    source_arn            = aws_ses_email_identity.sender.arn
    from_email_address    = "Claurich claims portal <${var.sender_email}>"
  }

  verification_message_template {
    default_email_option = "CONFIRM_WITH_CODE"
    email_subject        = "Your Claurich claims portal code"
    email_message        = "Your code to finish signing up to the Claurich claims portal is {####}. It expires shortly."
  }

  lambda_config {
    pre_sign_up = aws_lambda_function.signup.arn
  }
}

# The web page's client: no secret (it runs in a browser), and only the passwordless flow.
resource "aws_cognito_user_pool_client" "web" {
  name         = "${var.prefix}-portal-web"
  user_pool_id = aws_cognito_user_pool.this.id

  generate_secret               = false
  explicit_auth_flows           = ["ALLOW_USER_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"]
  prevent_user_existence_errors = "ENABLED"
  enable_token_revocation       = true

  # A working day per sign-in; the page signs in again after that.
  id_token_validity      = 8
  access_token_validity  = 8
  refresh_token_validity = 1
  auth_session_validity  = 10 # minutes to type the code
  token_validity_units {
    id_token      = "hours"
    access_token  = "hours"
    refresh_token = "days"
  }
}

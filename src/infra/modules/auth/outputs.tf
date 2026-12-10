output "user_pool_id" {
  value = aws_cognito_user_pool.this.id
}

output "user_pool_client_id" {
  value = aws_cognito_user_pool_client.web.id
}

# API Gateway's JWT authorizer trusts tokens from this issuer only.
output "issuer" {
  value = "https://${aws_cognito_user_pool.this.endpoint}"
}

output "log_group" {
  value = aws_cloudwatch_log_group.signup.name
}

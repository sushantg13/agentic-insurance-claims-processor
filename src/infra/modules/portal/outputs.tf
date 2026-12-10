output "url" {
  description = "The portal's address."
  value       = "https://${aws_cloudfront_distribution.this.domain_name}"
}

output "api_log_group" {
  value = aws_cloudwatch_log_group.api.name
}

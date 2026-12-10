output "precheck" {
  value = { arn = aws_sqs_queue.precheck.arn, url = aws_sqs_queue.precheck.url }
}

output "precheck_dlq" {
  value = { arn = aws_sqs_queue.precheck_dlq.arn, url = aws_sqs_queue.precheck_dlq.url }
}

output "screen" {
  value = { arn = aws_sqs_queue.screen.arn, url = aws_sqs_queue.screen.url }
}

output "screen_dlq" {
  value = { arn = aws_sqs_queue.screen_dlq.arn, url = aws_sqs_queue.screen_dlq.url }
}

output "fact_extractor" {
  value = { arn = aws_sqs_queue.fact_extractor.arn, url = aws_sqs_queue.fact_extractor.url }
}

output "fact_extractor_dlq" {
  value = { arn = aws_sqs_queue.fact_extractor_dlq.arn, url = aws_sqs_queue.fact_extractor_dlq.url }
}

output "coverage" {
  value = { arn = aws_sqs_queue.coverage.arn, url = aws_sqs_queue.coverage.url }
}

output "coverage_dlq" {
  value = { arn = aws_sqs_queue.coverage_dlq.arn, url = aws_sqs_queue.coverage_dlq.url }
}

output "exclusions" {
  value = { arn = aws_sqs_queue.exclusions.arn, url = aws_sqs_queue.exclusions.url }
}

output "exclusions_dlq" {
  value = { arn = aws_sqs_queue.exclusions_dlq.arn, url = aws_sqs_queue.exclusions_dlq.url }
}

output "exclusions_agent" {
  value = { arn = aws_sqs_queue.exclusions_agent.arn, url = aws_sqs_queue.exclusions_agent.url }
}

output "exclusions_agent_dlq" {
  value = { arn = aws_sqs_queue.exclusions_agent_dlq.arn, url = aws_sqs_queue.exclusions_agent_dlq.url }
}

output "assessment" {
  value = { arn = aws_sqs_queue.assessment.arn, url = aws_sqs_queue.assessment.url }
}

output "assessment_dlq" {
  value = { arn = aws_sqs_queue.assessment_dlq.arn, url = aws_sqs_queue.assessment_dlq.url }
}

output "intake_failures" {
  value = { arn = aws_sqs_queue.intake_failures.arn, url = aws_sqs_queue.intake_failures.url }
}

output "pipe_dlq" {
  value = { arn = aws_sqs_queue.pipe_dlq.arn, url = aws_sqs_queue.pipe_dlq.url }
}

output "pds_bundler_failures" {
  value = { arn = aws_sqs_queue.pds_bundler_failures.arn, url = aws_sqs_queue.pds_bundler_failures.url }
}

output "pds_conditions" {
  value = { arn = aws_sqs_queue.pds_conditions.arn, url = aws_sqs_queue.pds_conditions.url }
}

output "pds_conditions_dlq" {
  value = { arn = aws_sqs_queue.pds_conditions_dlq.arn, url = aws_sqs_queue.pds_conditions_dlq.url }
}

output "audit" {
  value = { arn = aws_sqs_queue.audit.arn, url = aws_sqs_queue.audit.url }
}

output "audit_dlq" {
  value = { arn = aws_sqs_queue.audit_dlq.arn, url = aws_sqs_queue.audit_dlq.url }
}

output "inbox_bucket" {
  description = "Drop claim folders here."
  value       = module.s3.inbox_bucket.id
}

output "evidence_bucket" {
  description = "Write-once copies of accepted submissions and attachments."
  value       = module.s3.evidence_bucket.id
}

output "knowledge_bucket" {
  description = "Each PDS's OKF bundle, published by PDS ingestion."
  value       = module.s3.knowledge_bucket.id
}

output "pds_sources_bucket" {
  description = "Upload a PDS's Markdown here as <product>/<pds_id>.md, such as home/CLA-HOME-2027.md."
  value       = module.s3.pds_sources_bucket.id
}

output "derived_bucket" {
  description = "Each PDS's exclusion catalogue and conditions, made by the ingestion stages."
  value       = module.s3.derived_bucket.id
}

output "pds_table" {
  value = module.dynamodb.pds_table.name
}

output "claims_table" {
  value = module.dynamodb.claims_table.name
}

output "policies_table" {
  value = module.dynamodb.policies_table.name
}

output "intake_log_table" {
  value = module.dynamodb.intake_log_table.name
}

output "precheck_queue_url" {
  value = module.sqs.precheck.url
}

output "screen_queue_url" {
  value = module.sqs.screen.url
}

output "fact_extractor_queue_url" {
  value = module.sqs.fact_extractor.url
}

output "coverage_queue_url" {
  value = module.sqs.coverage.url
}

output "exclusions_queue_url" {
  value = module.sqs.exclusions.url
}

output "exclusions_agent_queue_url" {
  value = module.sqs.exclusions_agent.url
}

output "assessment_queue_url" {
  value = module.sqs.assessment.url
}

output "dead_letter_queue_urls" {
  value = {
    precheck         = module.sqs.precheck_dlq.url
    screen           = module.sqs.screen_dlq.url
    fact_extractor   = module.sqs.fact_extractor_dlq.url
    coverage         = module.sqs.coverage_dlq.url
    exclusions       = module.sqs.exclusions_dlq.url
    exclusions_agent = module.sqs.exclusions_agent_dlq.url
    assessment       = module.sqs.assessment_dlq.url
    intake_failures  = module.sqs.intake_failures.url
    pipe             = module.sqs.pipe_dlq.url
    pds_bundler      = module.sqs.pds_bundler_failures.url
    pds_conditions   = module.sqs.pds_conditions_dlq.url
  }
}

output "log_groups" {
  value = {
    intake           = module.intake_lambda.log_group
    precheck         = module.precheck_lambda.log_group
    screen           = module.screen_lambda.log_group
    fact_extractor   = module.fact_extractor_lambda.log_group
    coverage         = module.coverage_lambda.log_group
    exclusions       = module.exclusions_lambda.log_group
    exclusions_agent = module.exclusions_agent_lambda.log_group
    worker           = module.worker_lambda.log_group
    pds_bundler      = module.pds_bundler_lambda.log_group
    pds_conditions   = module.pds_conditions_lambda.log_group
  }
}

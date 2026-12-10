output "inbox_bucket" {
  value = module.infra.inbox_bucket
}

output "evidence_bucket" {
  value = module.infra.evidence_bucket
}

output "knowledge_bucket" {
  value = module.infra.knowledge_bucket
}

output "pds_sources_bucket" {
  value = module.infra.pds_sources_bucket
}

output "derived_bucket" {
  value = module.infra.derived_bucket
}

output "pds_table" {
  value = module.infra.pds_table
}

output "claims_table" {
  value = module.infra.claims_table
}

output "policies_table" {
  value = module.infra.policies_table
}

output "intake_log_table" {
  value = module.infra.intake_log_table
}

output "screen_queue_url" {
  value = module.infra.screen_queue_url
}

output "fact_extractor_queue_url" {
  value = module.infra.fact_extractor_queue_url
}

output "coverage_queue_url" {
  value = module.infra.coverage_queue_url
}

output "exclusions_queue_url" {
  value = module.infra.exclusions_queue_url
}

output "exclusions_agent_queue_url" {
  value = module.infra.exclusions_agent_queue_url
}

output "assessment_queue_url" {
  value = module.infra.assessment_queue_url
}

output "dead_letter_queue_urls" {
  value = module.infra.dead_letter_queue_urls
}

output "log_groups" {
  value = module.infra.log_groups
}

output "portal_url" {
  value = module.infra.portal_url
}

output "portal_user_pool_id" {
  value = module.infra.portal_user_pool_id
}

output "audit_table" {
  value = module.infra.audit_table
}

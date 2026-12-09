output "inbox_bucket" {
  value = { id = aws_s3_bucket.inbox.id, arn = aws_s3_bucket.inbox.arn }
}

output "evidence_bucket" {
  value = { id = aws_s3_bucket.evidence.id, arn = aws_s3_bucket.evidence.arn }
}

output "knowledge_bucket" {
  value = { id = aws_s3_bucket.knowledge.id, arn = aws_s3_bucket.knowledge.arn }
}

output "pds_sources_bucket" {
  value = { id = aws_s3_bucket.pds_sources.id, arn = aws_s3_bucket.pds_sources.arn }
}

output "derived_bucket" {
  value = { id = aws_s3_bucket.derived.id, arn = aws_s3_bucket.derived.arn }
}

# One item per lodged claim. Its stream feeds status changes to the pipes,
# which move each claim to its next queue.
resource "aws_dynamodb_table" "claims" {
  name                        = "${var.prefix}-claims"
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "claim_id"
  stream_enabled              = true
  stream_view_type            = "NEW_IMAGE"
  deletion_protection_enabled = var.deletion_protection

  attribute {
    name = "claim_id"
    type = "S"
  }

  point_in_time_recovery {
    enabled = true
  }
}

# Policy register: the stand-in for Claurich's policy system, seeded from a file.
resource "aws_dynamodb_table" "policies" {
  name                        = "${var.prefix}-policies"
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "policy_id"
  deletion_protection_enabled = var.deletion_protection

  attribute {
    name = "policy_id"
    type = "S"
  }
}

# Every intake decision, keyed by the inbox object and S3 event sequencer:
# accepted, duplicate, conflict or rejected, with reasons.
resource "aws_dynamodb_table" "intake_log" {
  name                        = "${var.prefix}-intake-log"
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "intake_id"
  deletion_protection_enabled = var.deletion_protection

  attribute {
    name = "intake_id"
    type = "S"
  }
}

# One item per PDS uploaded for ingestion: its product, status (RECEIVED, BUNDLED, READY or
# FAILED) and what each ingestion stage made. Its stream will start the conditions stage.
resource "aws_dynamodb_table" "pds" {
  name                        = "${var.prefix}-pds"
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "pds_id"
  stream_enabled              = true
  stream_view_type            = "NEW_IMAGE"
  deletion_protection_enabled = var.deletion_protection

  attribute {
    name = "pds_id"
    type = "S"
  }

  point_in_time_recovery {
    enabled = true
  }
}

# The audit trail: one item per event in a claim's life (decided, routed, reviewed), written once by
# the audit Lambda and never changed. The locked JSON copy in the evidence bucket is the record of
# truth; each item carries that copy's SHA-256, so any change to an item would show. The indexes
# answer "every record for this policyholder", "on this day" and "with this outcome".
resource "aws_dynamodb_table" "audit" {
  name                        = "${var.prefix}-audit"
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "claim_id"
  range_key                   = "event_key"
  deletion_protection_enabled = var.deletion_protection

  attribute {
    name = "claim_id"
    type = "S"
  }

  attribute {
    name = "event_key"
    type = "S"
  }

  attribute {
    name = "policyholder_id"
    type = "S"
  }

  attribute {
    name = "event_date"
    type = "S"
  }

  attribute {
    name = "outcome"
    type = "S"
  }

  attribute {
    name = "event_at"
    type = "S"
  }

  global_secondary_index {
    name            = "by_policyholder"
    hash_key        = "policyholder_id"
    range_key       = "event_at"
    projection_type = "ALL"
  }

  global_secondary_index {
    name            = "by_date"
    hash_key        = "event_date"
    range_key       = "event_at"
    projection_type = "ALL"
  }

  global_secondary_index {
    name            = "by_outcome"
    hash_key        = "outcome"
    range_key       = "event_at"
    projection_type = "ALL"
  }

  point_in_time_recovery {
    enabled = true
  }
}

# Root module: wires the parts of the intake architecture together.
# Each module owns its resources and the IAM role that goes with them.

data "aws_caller_identity" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id
  prefix     = "${var.project}-${var.env}"

  # Each Lambda ships only its own folder in src/lambdas, plus the shared folder.
  # Markdown files are included because the prompts are, and JSON because the PDS bundler's product templates are.
  lambdas_dir = "${path.module}/../lambdas"
  lambdas     = ["intake", "precheck", "screen", "fact_extractor", "coverage", "exclusions", "exclusions_agent", "worker", "pds_bundler", "pds_conditions"]

  packages = {
    for name in local.lambdas : name => {
      path = data.archive_file.lambda[name].output_path
      hash = data.archive_file.lambda[name].output_base64sha256
    }
  }
}

data "archive_file" "lambda" {
  for_each = toset(local.lambdas)

  type        = "zip"
  output_path = "${path.module}/.build/${each.key}.zip"

  dynamic "source" {
    for_each = fileset(local.lambdas_dir, "{${each.key},shared}/*.{py,md,json}")
    content {
      content  = file("${local.lambdas_dir}/${source.value}")
      filename = source.value
    }
  }
}

# Third-party Python packages. Build with scripts/build_anthropic_layer.sh first.
data "archive_file" "anthropic_layer" {
  type        = "zip"
  source_dir  = "${path.module}/.build/anthropic-layer"
  output_path = "${path.module}/.build/anthropic-layer.zip"
}

resource "aws_lambda_layer_version" "anthropic" {
  layer_name               = "${local.prefix}-anthropic"
  filename                 = data.archive_file.anthropic_layer.output_path
  source_code_hash         = data.archive_file.anthropic_layer.output_base64sha256
  compatible_runtimes      = ["python3.12"]
  compatible_architectures = ["arm64"]
}

# The gateway's API key and base URL are put in Secrets Manager by hand, so they
# never enter Terraform state. Terraform only looks the secret up to grant the
# screen and fact extractor access to it.
# Create it before applying, named for example insurance-claims-workflow-dev/anthropic-gateway.
data "aws_secretsmanager_secret" "anthropic" {
  name = "${local.prefix}/anthropic-gateway"
}

# TypeSafe's key for Jev, put in Secrets Manager by hand in the same way.
data "aws_secretsmanager_secret" "jev" {
  name = var.jev_secret_name
}

module "s3" {
  source = "./modules/s3"

  prefix                  = local.prefix
  account_id              = local.account_id
  inbox_retention_days    = var.inbox_retention_days
  evidence_lock_mode      = var.evidence_lock_mode
  evidence_retention_days = var.evidence_retention_days
}

module "dynamodb" {
  source = "./modules/dynamodb"

  prefix              = local.prefix
  deletion_protection = var.deletion_protection
}

module "sqs" {
  source = "./modules/sqs"

  prefix                                      = local.prefix
  precheck_visibility_timeout_seconds         = var.precheck_timeout_seconds * 6
  screen_visibility_timeout_seconds           = var.screen_timeout_seconds * 6
  fact_extractor_visibility_timeout_seconds   = var.fact_extractor_timeout_seconds * 6
  coverage_visibility_timeout_seconds         = var.coverage_timeout_seconds * 6
  exclusions_visibility_timeout_seconds       = var.exclusions_timeout_seconds * 6
  exclusions_agent_visibility_timeout_seconds = var.exclusions_agent_timeout_seconds * 6
  assessment_visibility_timeout_seconds       = var.worker_timeout_seconds * 6
  pds_conditions_visibility_timeout_seconds   = var.pds_conditions_timeout_seconds * 6
  max_receive_count                           = var.max_receive_count
}

module "intake_lambda" {
  source = "./modules/lambda/intake"

  prefix             = local.prefix
  account_id         = local.account_id
  package            = local.packages["intake"]
  timeout_seconds    = var.intake_timeout_seconds
  log_retention_days = var.log_retention_days
  inbox_bucket       = module.s3.inbox_bucket
  evidence_bucket    = module.s3.evidence_bucket
  claims_table       = module.dynamodb.claims_table
  policies_table     = module.dynamodb.policies_table
  intake_log_table   = module.dynamodb.intake_log_table
  failure_queue_arn  = module.sqs.intake_failures.arn
}

# Claim status drives the flow: each pipe watches the claims stream for one
# status and queues the claim for the next Lambda.
#   RECEIVED (new item)   -> precheck queue   -> precheck Lambda
#   PRECHECKED (update)   -> screen queue     -> screen Lambda
#   SCREENED (update)     -> fact extractor queue -> fact extractor Lambda
#   EXTRACTED (update)    -> coverage queue   -> coverage Lambda
#   COVERED (update)      -> exclusions queue -> exclusions Lambda
#   EXCLUSIONS_SCREENED (update) -> exclusions agent queue -> exclusions agent Lambda
#   EXCLUSIONS_JUDGED, NO_COVER or NEEDS_REVIEW (update) -> assessment queue -> worker Lambda (the decision)
module "precheck_pipe" {
  source = "./modules/eventbridge_pipe"

  prefix      = local.prefix
  account_id  = local.account_id
  name        = "claims-to-precheck"
  description = "Newly lodged claims to the precheck queue"
  filter_pattern = {
    eventName = ["INSERT"]
    dynamodb  = { NewImage = { status = { S = ["RECEIVED"] } } }
  }
  stream_arn            = module.dynamodb.claims_table.stream_arn
  target_queue_arn      = module.sqs.precheck.arn
  dead_letter_queue_arn = module.sqs.pipe_dlq.arn
}

module "precheck_lambda" {
  source = "./modules/lambda/precheck"

  prefix             = local.prefix
  package            = local.packages["precheck"]
  timeout_seconds    = var.precheck_timeout_seconds
  log_retention_days = var.log_retention_days
  max_concurrency    = var.precheck_max_concurrency
  evidence_bucket    = module.s3.evidence_bucket
  claims_table       = module.dynamodb.claims_table
  policies_table     = module.dynamodb.policies_table
  pds_table          = module.dynamodb.pds_table
  precheck_queue_arn = module.sqs.precheck.arn
}

# Only the update that sets PRECHECKED matches. The precheck writes the status
# and its record in one update, and nothing else changes a PRECHECKED claim
# before the screen moves it on, so each claim is queued once. A duplicate
# would be harmless: the screen only runs on a claim that is still PRECHECKED.
module "screen_pipe" {
  source = "./modules/eventbridge_pipe"

  prefix      = local.prefix
  account_id  = local.account_id
  name        = "claims-to-screen"
  description = "Prechecked claims to the injection screen queue"
  filter_pattern = {
    eventName = ["MODIFY"]
    dynamodb  = { NewImage = { status = { S = ["PRECHECKED"] } } }
  }
  stream_arn            = module.dynamodb.claims_table.stream_arn
  target_queue_arn      = module.sqs.screen.arn
  dead_letter_queue_arn = module.sqs.pipe_dlq.arn
}

module "screen_lambda" {
  source = "./modules/lambda/screen"

  prefix               = local.prefix
  package              = local.packages["screen"]
  anthropic_layer_arn  = aws_lambda_layer_version.anthropic.arn
  anthropic_secret_arn = data.aws_secretsmanager_secret.anthropic.arn
  anthropic_model_id   = var.anthropic_model_id
  timeout_seconds      = var.screen_timeout_seconds
  log_retention_days   = var.log_retention_days
  max_concurrency      = var.screen_max_concurrency
  evidence_bucket      = module.s3.evidence_bucket
  claims_table         = module.dynamodb.claims_table
  screen_queue_arn     = module.sqs.screen.arn
}

# Same reasoning as the screen pipe, one status later. FLAGGED claims never match.
module "fact_extractor_pipe" {
  source = "./modules/eventbridge_pipe"

  prefix      = local.prefix
  account_id  = local.account_id
  name        = "claims-to-fact-extractor"
  description = "Screened claims to the fact extractor queue"
  filter_pattern = {
    eventName = ["MODIFY"]
    dynamodb  = { NewImage = { status = { S = ["SCREENED"] } } }
  }
  stream_arn            = module.dynamodb.claims_table.stream_arn
  target_queue_arn      = module.sqs.fact_extractor.arn
  dead_letter_queue_arn = module.sqs.pipe_dlq.arn
}

module "fact_extractor_lambda" {
  source = "./modules/lambda/fact_extractor"

  prefix                   = local.prefix
  package                  = local.packages["fact_extractor"]
  anthropic_layer_arn      = aws_lambda_layer_version.anthropic.arn
  anthropic_secret_arn     = data.aws_secretsmanager_secret.anthropic.arn
  anthropic_model_id       = var.anthropic_model_id
  timeout_seconds          = var.fact_extractor_timeout_seconds
  log_retention_days       = var.log_retention_days
  max_concurrency          = var.fact_extractor_max_concurrency
  evidence_bucket          = module.s3.evidence_bucket
  claims_table             = module.dynamodb.claims_table
  fact_extractor_queue_arn = module.sqs.fact_extractor.arn
}

# Same reasoning again, one status later.
module "coverage_pipe" {
  source = "./modules/eventbridge_pipe"

  prefix      = local.prefix
  account_id  = local.account_id
  name        = "claims-to-coverage"
  description = "Claims with a fact sheet to the coverage queue"
  filter_pattern = {
    eventName = ["MODIFY"]
    dynamodb  = { NewImage = { status = { S = ["EXTRACTED"] } } }
  }
  stream_arn            = module.dynamodb.claims_table.stream_arn
  target_queue_arn      = module.sqs.coverage.arn
  dead_letter_queue_arn = module.sqs.pipe_dlq.arn
}

module "coverage_lambda" {
  source = "./modules/lambda/coverage"

  prefix               = local.prefix
  package              = local.packages["coverage"]
  anthropic_layer_arn  = aws_lambda_layer_version.anthropic.arn
  anthropic_secret_arn = data.aws_secretsmanager_secret.anthropic.arn
  anthropic_model_id   = var.anthropic_model_id
  timeout_seconds      = var.coverage_timeout_seconds
  log_retention_days   = var.log_retention_days
  max_concurrency      = var.coverage_max_concurrency
  evidence_bucket      = module.s3.evidence_bucket
  knowledge_bucket     = module.s3.knowledge_bucket
  claims_table         = module.dynamodb.claims_table
  coverage_queue_arn   = module.sqs.coverage.arn
}

# NO_COVER and NEEDS_REVIEW claims never match; they go straight to the decision.
module "exclusions_pipe" {
  source = "./modules/eventbridge_pipe"

  prefix      = local.prefix
  account_id  = local.account_id
  name        = "claims-to-exclusions"
  description = "Covered claims to the exclusions queue"
  filter_pattern = {
    eventName = ["MODIFY"]
    dynamodb  = { NewImage = { status = { S = ["COVERED"] } } }
  }
  stream_arn            = module.dynamodb.claims_table.stream_arn
  target_queue_arn      = module.sqs.exclusions.arn
  dead_letter_queue_arn = module.sqs.pipe_dlq.arn
}

module "exclusions_lambda" {
  source = "./modules/lambda/exclusions"

  prefix               = local.prefix
  package              = local.packages["exclusions"]
  jev_secret_arn       = data.aws_secretsmanager_secret.jev.arn
  jev_secret_field     = var.jev_secret_field
  timeout_seconds      = var.exclusions_timeout_seconds
  log_retention_days   = var.log_retention_days
  max_concurrency      = var.exclusions_max_concurrency
  evidence_bucket      = module.s3.evidence_bucket
  derived_bucket       = module.s3.derived_bucket
  claims_table         = module.dynamodb.claims_table
  exclusions_queue_arn = module.sqs.exclusions.arn
}

module "exclusions_agent_pipe" {
  source = "./modules/eventbridge_pipe"

  prefix      = local.prefix
  account_id  = local.account_id
  name        = "claims-to-exclusions-agent"
  description = "Claims with exclusions screened by Jev to the exclusions agent queue"
  filter_pattern = {
    eventName = ["MODIFY"]
    dynamodb  = { NewImage = { status = { S = ["EXCLUSIONS_SCREENED"] } } }
  }
  stream_arn            = module.dynamodb.claims_table.stream_arn
  target_queue_arn      = module.sqs.exclusions_agent.arn
  dead_letter_queue_arn = module.sqs.pipe_dlq.arn
}

module "exclusions_agent_lambda" {
  source = "./modules/lambda/exclusions_agent"

  prefix                     = local.prefix
  package                    = local.packages["exclusions_agent"]
  anthropic_layer_arn        = aws_lambda_layer_version.anthropic.arn
  anthropic_secret_arn       = data.aws_secretsmanager_secret.anthropic.arn
  anthropic_model_id         = var.anthropic_model_id
  timeout_seconds            = var.exclusions_agent_timeout_seconds
  log_retention_days         = var.log_retention_days
  max_concurrency            = var.exclusions_agent_max_concurrency
  evidence_bucket            = module.s3.evidence_bucket
  derived_bucket             = module.s3.derived_bucket
  claims_table               = module.dynamodb.claims_table
  exclusions_agent_queue_arn = module.sqs.exclusions_agent.arn
}

# Three statuses are ready for the decision. Each is set once, by one update, so each claim is queued once.
module "assessment_pipe" {
  source = "./modules/eventbridge_pipe"

  prefix      = local.prefix
  account_id  = local.account_id
  name        = "claims-to-assessment"
  description = "Claims ready for the decision to the assessment queue"
  filter_pattern = {
    eventName = ["MODIFY"]
    dynamodb  = { NewImage = { status = { S = ["EXCLUSIONS_JUDGED", "NO_COVER", "NEEDS_REVIEW"] } } }
  }
  stream_arn            = module.dynamodb.claims_table.stream_arn
  target_queue_arn      = module.sqs.assessment.arn
  dead_letter_queue_arn = module.sqs.pipe_dlq.arn
}

module "worker_lambda" {
  source = "./modules/lambda/worker"

  prefix               = local.prefix
  package              = local.packages["worker"]
  timeout_seconds      = var.worker_timeout_seconds
  log_retention_days   = var.log_retention_days
  max_concurrency      = var.worker_max_concurrency
  claims_table         = module.dynamodb.claims_table
  assessment_queue_arn = module.sqs.assessment.arn
}

# PDS ingestion, once per PDS and apart from the claims flow. A sensei uploads a PDS's Markdown
# to the PDS sources bucket as <product>/<pds_id>.md:
#   upload -> pds_bundler Lambda -> OKF bundle in the knowledge bucket, exclusion catalogue in the
#   derived bucket, the PDS BUNDLED in the pds table.
#   BUNDLED (pds table update) -> pds conditions queue -> pds_conditions Lambda -> conditions in the
#   derived bucket, the PDS READY.
module "pds_bundler_lambda" {
  source = "./modules/lambda/pds_bundler"

  prefix               = local.prefix
  account_id           = local.account_id
  package              = local.packages["pds_bundler"]
  anthropic_layer_arn  = aws_lambda_layer_version.anthropic.arn
  anthropic_secret_arn = data.aws_secretsmanager_secret.anthropic.arn
  anthropic_model_id   = var.pds_model_id
  timeout_seconds      = var.pds_bundler_timeout_seconds
  log_retention_days   = var.log_retention_days
  pds_sources_bucket   = module.s3.pds_sources_bucket
  knowledge_bucket     = module.s3.knowledge_bucket
  derived_bucket       = module.s3.derived_bucket
  pds_table            = module.dynamodb.pds_table
  failure_queue_arn    = module.sqs.pds_bundler_failures.arn
}

# Only the update that sets BUNDLED matches; the conditions stage writes the item only to finish it.
module "pds_conditions_pipe" {
  source = "./modules/eventbridge_pipe"

  prefix      = local.prefix
  account_id  = local.account_id
  name        = "pds-to-conditions"
  description = "Bundled PDSs to the conditions queue"
  filter_pattern = {
    eventName = ["MODIFY"]
    dynamodb  = { NewImage = { status = { S = ["BUNDLED"] } } }
  }
  stream_arn            = module.dynamodb.pds_table.stream_arn
  key                   = "pds_id"
  target_queue_arn      = module.sqs.pds_conditions.arn
  dead_letter_queue_arn = module.sqs.pipe_dlq.arn
}

module "pds_conditions_lambda" {
  source = "./modules/lambda/pds_conditions"

  prefix                   = local.prefix
  package                  = local.packages["pds_conditions"]
  anthropic_layer_arn      = aws_lambda_layer_version.anthropic.arn
  anthropic_secret_arn     = data.aws_secretsmanager_secret.anthropic.arn
  anthropic_model_id       = var.pds_model_id
  timeout_seconds          = var.pds_conditions_timeout_seconds
  log_retention_days       = var.log_retention_days
  derived_bucket           = module.s3.derived_bucket
  pds_table                = module.dynamodb.pds_table
  pds_conditions_queue_arn = module.sqs.pds_conditions.arn
}

# The modules were renamed after first apply. These blocks tell Terraform the
# resources moved address, so it renames them in state instead of recreating them.
moved {
  from = module.storage
  to   = module.s3
}

moved {
  from = module.database
  to   = module.dynamodb
}

moved {
  from = module.queues
  to   = module.sqs
}

moved {
  from = module.claims_pipe
  to   = module.eventbridge_pipe
}

moved {
  from = module.eventbridge_pipe
  to   = module.assessment_pipe
}

moved {
  from = module.intake
  to   = module.intake_lambda
}

moved {
  from = module.worker
  to   = module.worker_lambda
}

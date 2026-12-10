module "infra" {
  source = "../../../"

  project = var.project
  env     = var.env
  region  = var.region

  portal_sender_email = var.portal_sender_email
  git_commit          = var.git_commit
}

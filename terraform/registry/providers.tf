provider "aws" {
  region = var.aws_region

  # Prevent accidental deployment into another AWS account.
  allowed_account_ids = [var.aws_account_id]

  # Apply consistent tags to supported AWS resources.
  default_tags {
    tags = var.tags
  }
}
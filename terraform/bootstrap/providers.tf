provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "SecureLink"
      Environment = "Bootstrap"
      ManagedBy   = "Terraform"
    }
  }
}
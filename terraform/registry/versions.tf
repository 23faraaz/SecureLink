terraform {
  # Restrict Terraform to compatible versions.
  required_version = ">= 1.10.0, < 2.0.0"

  required_providers {
    aws = {
      source = "hashicorp/aws"

      # Allow updates within AWS provider version 6.
      version = "~> 6.0"
    }
  }
}
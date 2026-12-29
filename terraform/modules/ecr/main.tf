# Create a private ECR repository for each application service.
resource "aws_ecr_repository" "this" {
  name = var.repository_name

  # Prevent existing image tags from being overwritten.
  image_tag_mutability = "IMMUTABLE"

  # Prevent deletion while the repository contains images.
  force_delete = false

  # Encrypt container images at rest without requiring
  # an additional customer-managed KMS key.
  encryption_configuration {
    encryption_type = "AES256"
  }

  # Scan images for vulnerabilities when they are pushed.
  image_scanning_configuration {
    scan_on_push = true
  }

  # Protect the repository from accidental Terraform deletion.
  lifecycle {
    prevent_destroy = true
  }

  tags = merge(var.tags, {
    Name = var.repository_name
  })
}

# Define image retention rules to control storage costs.
locals {
  lifecycle_policy_json = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Expire untagged images older than ${var.untagged_retention_days} days"

        # Remove older untagged images.
        selection = {
          tagStatus   = "untagged"
          countType   = "sinceImagePushed"
          countUnit   = "days"
          countNumber = var.untagged_retention_days
        }

        action = {
          type = "expire"
        }
      },
      {
        rulePriority = 2
        description  = "Retain the newest ${var.retained_image_count} images"

        # Limit the total number of retained images
        # while keeping recent versions for rollback.
        selection = {
          tagStatus   = "any"
          countType   = "imageCountMoreThan"
          countNumber = var.retained_image_count
        }

        action = {
          type = "expire"
        }
      }
    ]
  })
}

# Apply the lifecycle policy when image cleanup is enabled.
resource "aws_ecr_lifecycle_policy" "this" {
  count = var.enable_lifecycle_policy ? 1 : 0

  repository = aws_ecr_repository.this.name
  policy     = local.lifecycle_policy_json
}
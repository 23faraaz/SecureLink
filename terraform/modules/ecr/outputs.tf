# Repository name used when publishing container images.
output "repository_name" {
  description = "Name of the ECR repository."
  value       = aws_ecr_repository.this.name
}

# Repository ARN used to scope IAM permissions.
output "repository_arn" {
  description = "ARN for least-privilege push and pull permissions."
  value       = aws_ecr_repository.this.arn
}

# Repository URL used by GitHub Actions and ECS task definitions.
output "repository_url" {
  description = "URL of the ECR repository."
  value       = aws_ecr_repository.this.repository_url
}

# Expose the proposed lifecycle policy for review
# without enabling automatic image deletion.
output "lifecycle_policy_preview" {
  description = "Candidate lifecycle policy JSON."
  value       = local.lifecycle_policy_json
}
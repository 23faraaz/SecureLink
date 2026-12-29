# Return the names of all three ECR repositories.
output "repository_names" {
  description = "Names of the SecureLink ECR repositories."

  value = {
    for name, repo in module.ecr :
    name => repo.repository_name
  }
}

# Return repository ARNs for scoped IAM permissions.
output "repository_arns" {
  description = "Repository ARNs for ECS and publishing roles."

  value = {
    for name, repo in module.ecr :
    name => repo.repository_arn
  }
}

# Return repository URLs for image publishing and ECS deployments.
output "repository_urls" {
  description = "Repository URLs for publishing and deploying images."

  value = {
    for name, repo in module.ecr :
    name => repo.repository_url
  }
}

# Expose candidate lifecycle policies for review before cleanup.
output "lifecycle_policy_previews" {
  description = "Candidate lifecycle policy JSON for each repository."

  value = {
    for name, repo in module.ecr :
    name => repo.lifecycle_policy_preview
  }
}

# Show whether Terraform manages automatic image expiration.
output "retention_enabled" {
  description = "Whether automatic image expiration is configured."
  value       = var.enable_lifecycle_policy
}
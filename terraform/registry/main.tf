# Create a private ECR repository for each SecureLink service
# using the reusable ECR module.
module "ecr" {
  source = "../modules/ecr"

  for_each = var.repository_names

  repository_name         = each.value
  enable_lifecycle_policy = var.enable_lifecycle_policy
  retained_image_count    = var.retained_image_count
  untagged_retention_days = var.untagged_retention_days
  tags                    = var.tags
}
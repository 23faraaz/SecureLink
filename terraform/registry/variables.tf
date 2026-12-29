# AWS region where the ECR repositories will be created.
variable "aws_region" {
  description = "AWS region for container repositories."
  type        = string
  default     = "eu-west-2"
}

# Prevent deployment into an unintended AWS account.
variable "aws_account_id" {
  description = "Expected AWS account ID."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.aws_account_id))
    error_message = "Provide a twelve-digit AWS account ID."
  }
}

# Create a separate repository for each application service.
variable "repository_names" {
  description = "Names of the SecureLink ECR repositories."
  type        = set(string)

  default = [
    "securelink/api",
    "securelink/worker",
    "securelink/dashboard"
  ]
}

# Disable automatic cleanup until the retention policy is reviewed.
variable "enable_lifecycle_policy" {
  description = "Enable automatic image expiration."
  type        = bool
  default     = false
}

# Retain previous images to support deployment rollbacks.
variable "retained_image_count" {
  description = "Image count limit for the optional lifecycle policy."
  type        = number
  default     = 20
}

# Define the expiration threshold for untagged images.
variable "untagged_retention_days" {
  description = "Retention period for untagged images in days."
  type        = number
  default     = 7
}

# Apply consistent tags for governance and cost tracking.
variable "tags" {
  description = "Common tags applied to ECR resources."
  type        = map(string)

  default = {
    Project     = "securelink-ecsv2"
    Environment = "demo"
    ManagedBy   = "Terraform"
  }
}
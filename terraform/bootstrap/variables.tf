variable "aws_region" {
  description = "AWS region for Terraform state storage."
  type        = string
  default     = "eu-west-2"
}

variable "aws_account_id" {
  description = "Expected AWS account for bootstrap resources."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.aws_account_id))
    error_message = "Provide a twelve-digit AWS account ID."
  }
}

variable "state_bucket_name" {
  description = "Globally unique name for the Terraform state bucket."
  type        = string
}

variable "tags" {
  description = "Common tags applied to bootstrap resources."
  type        = map(string)

  default = {
    Project     = "securelink-ecsv2"
    Environment = "demo"
    ManagedBy   = "Terraform"
  }
}

# State files managed by our separate Terraform roots.
variable "state_keys" {
  description = "Exact state object keys that approved recovery roles can list and restore."
  type        = set(string)

  default = [
    "bootstrap/terraform.tfstate",
    "registry/terraform.tfstate",
    "application/terraform.tfstate"
  ]

  validation {
    condition = length(var.state_keys) > 0 && alltrue([
      for key in var.state_keys :
      endswith(key, ".tfstate") &&
      !startswith(key, "/") &&
      length(regexall("[?*]", key)) == 0
    ])

    error_message = "Provide exact relative .tfstate keys without wildcard characters."
  }
}

# Recovery access is disabled unless approved roles are supplied.
variable "state_recovery_role_arns" {
  description = "Same-account IAM roles approved for Terraform state recovery."
  type        = set(string)
  default     = []

  validation {
    condition = alltrue([
      for arn in var.state_recovery_role_arns :
      can(regex("^arn:aws:iam::${var.aws_account_id}:role/[A-Za-z0-9_+=,.@/-]+$", arn))
    ])

    error_message = "Recovery principals must be explicit same-account IAM role ARNs without wildcards."
  }
}

# Explicit administrators prevent accidental loss of KMS management access.
variable "state_kms_admin_principal_arns" {
  description = "Existing same-account IAM users or roles that administer the KMS key."
  type        = set(string)

  validation {
    condition = length(var.state_kms_admin_principal_arns) > 0 && alltrue([
      for arn in var.state_kms_admin_principal_arns :
      can(regex("^arn:aws:iam::${var.aws_account_id}:(role|user)/[A-Za-z0-9_+=,.@/-]+$", arn)) &&
      length(regexall("[?*]", arn)) == 0
    ])

    error_message = "Provide at least one existing same-account IAM administrator user or role without wildcards or STS session ARNs."
  }
}

# Allow approved backend and CI roles to use the key through S3.
variable "state_kms_role_arns" {
  description = "Same-account IAM roles permitted to use the Terraform state KMS key."
  type        = set(string)
  default     = []

  validation {
    condition = alltrue([
      for arn in var.state_kms_role_arns :
      can(regex("^arn:aws:iam::${var.aws_account_id}:role/[A-Za-z0-9_+=,.@/-]+$", arn)) &&
      length(regexall("[?*]", arn)) == 0
    ])

    error_message = "KMS users must be explicit same-account IAM role ARNs without wildcards."
  }
}

# Enable strict enforcement once all backend and CI clients
# explicitly use the customer-managed KMS key.
variable "enforce_state_kms_writes" {
  description = "Require state writes to explicitly use the configured KMS key."
  type        = bool
  default     = false
}
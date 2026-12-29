# Name of the private ECR repository.
variable "repository_name" {
  description = "Name of the private ECR repository."
  type        = string

  validation {
    condition = (
      length(var.repository_name) >= 2 &&
      length(var.repository_name) <= 256 &&
      can(regex(
        "^[a-z][a-z0-9]*(([.]|_|__|-+)[a-z0-9]+)*(/[a-z0-9]+(([.]|_|__|-+)[a-z0-9]+)*)*$",
        var.repository_name
      ))
    )

    error_message = "Provide a valid lowercase ECR repository name."
  }
}

# Keep automatic image deletion disabled until
# the retention policy has been reviewed.
variable "enable_lifecycle_policy" {
  description = "Enable automatic image expiration."
  type        = bool
  default     = false
}

# Limit image storage while retaining previous versions.
variable "retained_image_count" {
  description = "Number of images targeted for retention."
  type        = number
  default     = 20

  validation {
    condition = (
      var.retained_image_count == floor(var.retained_image_count) &&
      var.retained_image_count >= 10 &&
      var.retained_image_count <= 1000
    )

    error_message = "Retain a whole number between 10 and 1000 images."
  }
}

# Define when older untagged images become eligible for deletion.
variable "untagged_retention_days" {
  description = "Retention period for untagged images in days."
  type        = number
  default     = 7

  validation {
    condition = (
      var.untagged_retention_days == floor(var.untagged_retention_days) &&
      var.untagged_retention_days >= 1 &&
      var.untagged_retention_days <= 365
    )

    error_message = "Untagged retention must be between 1 and 365 whole days."
  }
}

# Receive common resource tags from the root module.
variable "tags" {
  description = "Common tags supplied by the registry root."
  type        = map(string)
  default     = {}
}
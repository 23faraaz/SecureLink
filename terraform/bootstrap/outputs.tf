output "state_bucket_name" {
  description = "Name of the Terraform remote state bucket."
  value       = aws_s3_bucket.state.id
}

output "state_bucket_arn" {
  description = "ARN of the Terraform remote state bucket."
  value       = aws_s3_bucket.state.arn
}

output "state_kms_key_arn" {
  description = "ARN of the KMS key used to encrypt Terraform state."
  value       = aws_kms_key.state.arn
}

output "state_kms_key_id" {
  description = "ID of the Terraform state encryption key."
  value       = aws_kms_key.state.key_id
}

output "state_kms_key_alias" {
  description = "Alias of the Terraform state encryption key."
  value       = aws_kms_alias.state.name
}

output "aws_region" {
  description = "AWS region containing the bootstrap resources."
  value       = var.aws_region
}
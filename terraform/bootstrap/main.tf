# Store Terraform state remotely.
resource "aws_s3_bucket" "state" {
  bucket        = var.state_bucket_name
  force_destroy = false

  # Protect the state bucket from accidental deletion.
  lifecycle {
    prevent_destroy = true
  }
}

# Keep previous state versions for recovery.
resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id

  versioning_configuration {
    status = "Enabled"
  }
}

# Encrypt Terraform state using our customer-managed KMS key.
resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.state.arn
    }

    # Reduce KMS API request costs using S3 Bucket Keys.
    # Object-level access is controlled through S3 policies.
    bucket_key_enabled = true
  }
}

# Prevent public access to Terraform state.
resource "aws_s3_bucket_public_access_block" "state" {
  bucket = aws_s3_bucket.state.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Disable ACLs and manage access through IAM and bucket policies.
resource "aws_s3_bucket_ownership_controls" "state" {
  bucket = aws_s3_bucket.state.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

locals {
  # Build object ARNs for the configured Terraform state files.
  state_object_arns = [
    for key in sort(tolist(var.state_keys)) :
    "${aws_s3_bucket.state.arn}/${key}"
  ]

  # Only grant recovery permissions when approved roles are supplied.
  recovery_statements = [
    for statement in [
      {
        Sid       = "AllowRecoveryVersioningCheck"
        Effect    = "Allow"
        Principal = { AWS = sort(tolist(var.state_recovery_role_arns)) }
        Action    = ["s3:GetBucketVersioning"]
        Resource  = [aws_s3_bucket.state.arn]
      },
      {
        Sid       = "AllowRecoveryVersionListing"
        Effect    = "Allow"
        Principal = { AWS = sort(tolist(var.state_recovery_role_arns)) }
        Action    = ["s3:ListBucketVersions"]
        Resource  = [aws_s3_bucket.state.arn]

        # Limit version listing to the configured state paths.
        Condition = {
          StringEquals = {
            "s3:prefix" = sort(tolist(var.state_keys))
          }
        }
      },
      {
        Sid       = "AllowRecoveryCopyAsNewVersion"
        Effect    = "Allow"
        Principal = { AWS = sort(tolist(var.state_recovery_role_arns)) }

        # Restore previous versions without granting deletion permissions.
        Action   = ["s3:GetObjectVersion", "s3:PutObject"]
        Resource = local.state_object_arns
      }
    ] : statement if length(var.state_recovery_role_arns) > 0
  ]

  # Enforce the correct encryption method and KMS key
  # once all state clients are configured.
  kms_enforcement_statements = [
    for statement in [
      {
        Sid       = "DenyIncorrectEncryption"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:PutObject"
        Resource  = ["${aws_s3_bucket.state.arn}/*"]

        Condition = {
          StringNotEquals = {
            "s3:x-amz-server-side-encryption" = "aws:kms"
          }
        }
      },
      {
        Sid       = "DenyIncorrectKMSKey"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:PutObject"
        Resource  = ["${aws_s3_bucket.state.arn}/*"]

        Condition = {
          StringNotEquals = {
            "s3:x-amz-server-side-encryption-aws-kms-key-id" = aws_kms_key.state.arn
          }
        }
      }
    ] : statement if var.enforce_state_kms_writes
  ]
}

# Enforce HTTPS, KMS write restrictions and optional recovery permissions.
resource "aws_s3_bucket_policy" "state" {
  bucket = aws_s3_bucket.state.id

  policy = jsonencode({
    Version = "2012-10-17"

    Statement = concat([
      {
        Sid       = "DenyInsecureTransport"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"

        Resource = [
          aws_s3_bucket.state.arn,
          "${aws_s3_bucket.state.arn}/*"
        ]

        # Reject requests made over HTTP.
        Condition = {
          Bool = {
            "aws:SecureTransport" = "false"
          }
        }
      }
    ], local.recovery_statements, local.kms_enforcement_statements)
  })

  depends_on = [aws_s3_bucket_public_access_block.state]
}
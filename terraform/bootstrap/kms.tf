data "aws_iam_policy_document" "state_kms" {

  # Allow approved administrators to manage the key.
  statement {
    sid    = "AllowKeyAdministration"
    effect = "Allow"

    principals {
      type        = "AWS"
      identifiers = sort(tolist(var.state_kms_admin_principal_arns))
    }

    actions = [
      "kms:DescribeKey",
      "kms:GetKeyPolicy",
      "kms:PutKeyPolicy",
      "kms:UpdateKeyDescription",
      "kms:EnableKeyRotation",
      "kms:GetKeyRotationStatus",
      "kms:ListResourceTags",
      "kms:TagResource",
      "kms:UntagResource",
      "kms:CreateAlias",
      "kms:UpdateAlias",
      "kms:DeleteAlias",
      "kms:CancelKeyDeletion"
    ]

    resources = ["*"]
  }

  # Allow approved identities to encrypt and decrypt state through S3.
  statement {
    sid    = "AllowStateEncryptionThroughS3"
    effect = "Allow"

    principals {
      type = "AWS"

      identifiers = sort(tolist(setunion(
        var.state_kms_admin_principal_arns,
        var.state_kms_role_arns,
        var.state_recovery_role_arns
      )))
    }

    actions = [
      "kms:Encrypt",
      "kms:Decrypt",
      "kms:GenerateDataKey"
    ]

    resources = ["*"]

    # Restrict cryptographic operations to S3 in our region.
    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["s3.${var.aws_region}.amazonaws.com"]
    }

    # Use bucket-level encryption context for S3 Bucket Keys.
    condition {
      test     = "StringEquals"
      variable = "kms:EncryptionContext:aws:s3:arn"
      values   = [aws_s3_bucket.state.arn]
    }
  }
}

resource "aws_kms_key" "state" {
  description              = "SecureLink Terraform state encryption key"
  customer_master_key_spec = "SYMMETRIC_DEFAULT"
  key_usage                = "ENCRYPT_DECRYPT"
  enable_key_rotation      = true
  deletion_window_in_days  = 30

  # Keep the safety check enabled to prevent key policy lockout.
  bypass_policy_lockout_safety_check = false

  policy = data.aws_iam_policy_document.state_kms.json

  # Protect the key from accidental Terraform deletion.
  lifecycle {
    prevent_destroy = true
  }
}

# Give the key a recognisable name.
resource "aws_kms_alias" "state" {
  name          = "alias/securelink-terraform-state"
  target_key_id = aws_kms_key.state.key_id
}
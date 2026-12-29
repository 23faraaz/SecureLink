# SecureLink Terraform bootstrap

This Terraform root manages an S3 state bucket and a customer-managed KMS key
in `eu-west-2`. It requires Terraform 1.10 or later in the 1.x series. The AWS
provider constraint is `~> 6.0`, and the dependency lock file selects 6.75.0.

## Implemented controls

- The S3 backend uses `bootstrap/terraform.tfstate` in the default workspace.
  It enables encryption with an explicit KMS key ARN and uses native S3
  locking through a matching `.tflock` object. [Terraform S3 backend](https://developer.hashicorp.com/terraform/language/backend/s3)
- The bucket enables versioning, all four S3 Block Public Access settings,
  and `BucketOwnerEnforced` object ownership. Its default encryption uses
  SSE-KMS with the customer-managed key and S3 Bucket Keys.
- The bucket policy denies requests over HTTP. The local configuration also
  enables strict KMS writes. The variable defaults to `false`. When enabled,
  the policy rejects `PutObject` unless the request explicitly specifies
  `aws:kms` and the configured key ARN. Bucket default encryption alone
  cannot satisfy these request-header conditions.
- The KMS key enables rotation and has a 30-day deletion window. The key
  policy limits state cryptographic operations to S3 in the configured region
  and the state bucket's encryption context. Terraform's `prevent_destroy`
  protects both the bucket and the key while those lifecycle rules remain
  in configuration.
- Recovery statements are conditional on explicit role ARNs. They allow
  version inspection and copying a listed state version back as a new
  version for configured state paths. The local inputs leave the recovery
  and additional KMS role lists empty.

## Verification

These captures are from 29 December 2026. The links show redacted screenshots.
Configuration readbacks and behavioral tests are reported separately.

| Configuration readback | Observed result |
| --- | --- |
| [Bucket encryption](evidence/s3-default-kms-encryption.webp) and [object encryption metadata](evidence/s3-object-encryption-metadata.webp) | The bucket default and the captured object showed `aws:kms`. |
| [Customer-managed key](evidence/kms-customer-managed-key-enabled.webp) and [key rotation](evidence/kms-key-rotation-enabled.webp) | The symmetric customer-managed key was enabled and rotation reported `true`. |
| [S3 versioning](evidence/s3-versioning-enabled.webp) | S3 reported `Enabled`. |
| [Block Public Access](evidence/s3-block-public-access.webp) | All four settings reported `true`. |
| [Object ownership](evidence/s3-bucket-owner-enforced.webp) | S3 reported `BucketOwnerEnforced`. |
| [KMS policy and Terraform plan](evidence/terraform-kms-policy-plan.webp) | The capture showed the KMS deny logic and a subsequent plan reporting no changes. |

| Behavioral test | Observed result |
| --- | --- |
| [Concurrent Terraform operation](evidence/terraform-s3-lock-contention.webp) | The competing process failed to acquire the state lock. S3 returned HTTP 412 `PreconditionFailed` on the lock write. |
| [Upload without encryption headers](evidence/s3-put-without-encryption-denied.png) | S3 returned `AccessDenied` with an explicit resource-policy deny. |
| [Upload requesting AES256](evidence/s3-put-with-aes256-denied.webp) | S3 returned `AccessDenied` with an explicit resource-policy deny. |
| [SSE-KMS upload with a nonmatching key](evidence/s3-put-with-nonmatching-kms-key-denied.webp) | S3 returned `AccessDenied` with an explicit resource-policy deny. |
| [Successful SSE-KMS upload](evidence/s3-kms-put-succeeded.webp) | S3 returned an object version and reported `ServerSideEncryption: aws:kms`. |

## Pending verification

Test the HTTP deny and anonymous access independently. Configure dedicated
backend and recovery roles, then verify their permissions with both allowed
and denied requests and run a state-version recovery drill. The captures
show configuration for rotation and lifecycle protections. Rotation over
time, attempted deletion, and use of the key by other principals still need
separate evidence.

## Private files

Keep Terraform state and backups, saved plans, private variable files,
credential files, and original screenshots out of Git. Keep the provider
lock file under version control. Supply the state bucket, key
(`bootstrap/terraform.tfstate`), region, and KMS key ARN in an ignored
`backend.hcl`. Use `terraform init -backend-config=backend.hcl` to load those
settings. For an existing checkout, confirm the values match the existing
backend before reconfiguring it.

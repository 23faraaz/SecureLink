# SecureLink — ECR Registry

This Terraform root configuration provisions three private Amazon ECR repositories for the SecureLink ECS v2 project. Container images will be published here before being deployed to ECS Fargate.

The registry is managed separately from the application infrastructure so images and rollback versions can be retained when the application is torn down.

## Architecture

```mermaid
flowchart LR
    A["Local Docker build / future GitHub Actions"] --> B["securelink/api"]
    A --> C["securelink/worker"]
    A --> D["securelink/dashboard"]
    B --> E["ECS Fargate - planned"]
    C --> E
    D --> E
```

| Repository | Service |
| --- | --- |
| `securelink/api` | Python FastAPI URL shortener |
| `securelink/worker` | Go SQS analytics worker |
| `securelink/dashboard` | Go analytics API |

All repositories use the reusable [ECR module](../modules/ecr/README.md), called using Terraform's `for_each`. This avoids duplicating repository configuration and keeps the security controls consistent.

## File structure

| File | Purpose |
| --- | --- |
| `versions.tf` | Terraform and AWS provider compatibility requirements. |
| `providers.tf` | AWS region, expected account and common resource tags. |
| `backend.tf` | Partial S3 backend with encryption and native state locking enabled. |
| `backend.hcl` | Local backend settings: bucket, state path, region and KMS key ARN. |
| `variables.tf` | Repository names, account, region, retention settings and tags. |
| `main.tf` | Calls the ECR child module once per repository. |
| `outputs.tf` | Repository names, ARNs, URLs, candidate lifecycle policies and retention setting. |

## Security and cost decisions

| Configuration | Reason |
| --- | --- |
| Private repositories | Images are accessible only to authorised identities. |
| AES256 encryption | Protects images at rest without creating an additional customer-managed KMS key. |
| Immutable image tags | Prevents existing tags being overwritten. Use a unique build tag, such as a Git commit SHA, and deploy by digest. |
| Scan on push | Requests vulnerability scanning when an image is published. |
| `force_delete = false` | Prevents Terraform from force-deleting non-empty repositories. |
| `prevent_destroy = true` | Guards against accidental Terraform destruction or replacement. |
| Automatic expiration disabled initially | Protects existing images until retention and rollback requirements are reviewed. |
| Separate remote state | Allows the registry to be managed independently from ECS and application resources. |

I chose AES256 for container images and customer-managed KMS encryption for Terraform state. State can contain sensitive infrastructure data, so stronger key control is valuable there. Container images should not contain secrets; encryption is not a substitute for secure image builds or access control.

Immutable tags prevent overwrites, not deletion. Neither immutability nor lifecycle rules automatically protect images used by ECS. A successful scan request also does not guarantee that an image is safe to deploy.

## Initialise the backend

The bootstrap must already exist. The registry uses the same encrypted S3 bucket and customer-managed KMS key, but a separate state path:

```text
registry/terraform.tfstate
```

Create a local `backend.hcl` from the actual bootstrap outputs:

```hcl
bucket     = "REPLACE_WITH_STATE_BUCKET"
key        = "registry/terraform.tfstate"
region     = "eu-west-2"
kms_key_id = "REPLACE_WITH_STATE_KMS_KEY_ARN"
```

The existing bucket policy requires the explicit KMS key ARN on writes. The S3 backend uses `encrypt = true` and `use_lockfile = true`. Do not reuse the bootstrap state path.

The expected AWS account is enforced by the provider. Backend access also depends on the caller's S3 and KMS permissions. Use authorised AWS credentials, preferably temporary credentials, and never put credentials into the backend configuration.

Set `aws_account_id` in a local, Git-ignored variable file such as
`account.auto.tfvars`. The public source requires this input.

## Deploy

From the repository root:

```bash
cd terraform/registry

aws sts get-caller-identity
terraform fmt -check
terraform init -backend-config=backend.hcl
terraform validate
terraform plan -out=registry.tfplan
```

Review the plan before applying. For a fresh deployment with the default settings, expect three ECR repositories and no lifecycle-policy resources, deletions or replacements.

If a repository already exists, do not attempt to recreate it; review it and import it into the appropriate module instance first.

```bash
terraform apply registry.tfplan
terraform output
terraform plan -lock-timeout=5s
```

The final plan should report no changes. The deployment record is below.

## Verify the deployment

Run the following using the same account and region as the deployment:

```bash
aws ecr describe-repositories \
  --region eu-west-2 \
  --repository-names securelink/api securelink/worker securelink/dashboard \
  --query 'repositories[].{Name:repositoryName,Mutability:imageTagMutability,Encryption:encryptionConfiguration.encryptionType,ScanOnPush:imageScanningConfiguration.scanOnPush}' \
  --output table
```

Expected: three repositories, immutable tags, AES256 encryption and scan-on-push configured. Registry-wide scanning settings should also be checked:

```bash
aws ecr get-registry-scanning-configuration --region eu-west-2
```

Verify remote state encryption without downloading state contents (replace the bucket placeholder with the bootstrap output):

```bash
aws s3api head-object \
  --bucket REPLACE_WITH_STATE_BUCKET \
  --key registry/terraform.tfstate \
  --query '{Encryption:ServerSideEncryption,KMSKey:SSEKMSKeyId,BucketKey:BucketKeyEnabled,Version:VersionId}'
```

Expected: SSE-KMS with the designated state key, Bucket Key enabled and a version ID.

## Publish and test images

Initially publish the verified Docker images using an authorised local identity. GitHub Actions OIDC publishing will be implemented later.

Authenticate Docker with the registry using an ECR login token:

```bash
REGION=eu-west-2
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
REGISTRY="${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com"

aws ecr get-login-password --region "$REGION" | \
  docker login --username AWS --password-stdin "$REGISTRY"
```

From the project root, choose the tested local image for each service, tag it with its unique release tag and push it to the matching repository. For example, if the local API image is named `securelink-api:latest`:

```bash
TAG=$(git rev-parse HEAD)
docker tag securelink-api:latest "$REGISTRY/securelink/api:$TAG"
docker push "$REGISTRY/securelink/api:$TAG"
```

Verify the local image name and architecture before tagging; it must match the intended source revision and future ECS runtime. Repeat for the worker and dashboard. Do not reuse an immutable release tag for a different build. If the tag already exists, inspect its digest and use the correct existing artifact or a new unique build tag.

Record the pushed digest for each service and verify scan completion and findings. An immutable-tag test should attempt to push a *different* harmless image to an existing disposable test tag, not overwrite a real release.

## Retention and rollback

Automatic lifecycle expiration is disabled by default. The optional policy targets untagged images older than seven days since push and images beyond the newest 20. Both settings are configurable.

Before enabling it, use an AWS ECR lifecycle-policy preview and review the exact affected image digests. The policy can expire tagged images, including versions still needed by ECS. An image count is not a guaranteed number of previous releases.

The proposed JSON is exposed through `lifecycle_policy_previews`. Reading that output alone does not run an AWS preview or activate deletion. See the [module README](../modules/ecr/README.md) for further details.

## Verification checklist

The project owner reported deploying all three private repositories, verifying
AES256 encryption, immutable tags and scan-on-push settings, and obtaining a
plan with no changes. The source configures SSE-KMS and native locking for
registry state. The [bootstrap verification](../bootstrap/README.md#verification)
records the shared backend's security tests.

The screenshots here document local application smoke checks:

- [Compose service status](evidence/compose-service-status.png)
- [Service readiness and URL creation](evidence/service-readiness-and-url-creation.webp)
- [HTTP redirect](evidence/api-redirect-response.webp)
- [API click statistics](evidence/api-click-statistics.webp)
- [Dashboard analytics](evidence/dashboard-url-analytics.webp)

Pending verification and delivery:

- [ ] Record a registry state object encryption readback.
- [ ] API, worker and dashboard images pushed successfully.
- [ ] Exact image digests recorded.
- [ ] Immutable tag overwrite rejected.
- [ ] Scan results reviewed for each image.
- [ ] Lifecycle-policy preview reviewed before enabling cleanup.

Future work: least-privilege publishing and pulling roles, GitHub OIDC, a CI vulnerability gate, ECS digest-based deployments and automatic rollback testing.

## Git and teardown

Keep private `backend.hcl`, Terraform state, saved plans, private variable inputs and credentials out of Git. Commit source files, a sanitised backend example and `.terraform.lock.hcl`.

ECR storage remains billable even when application services are stopped. Retain the repositories for future deployments or deliberately retire their contents and remove deletion safeguards only after confirming that no active deployment or rollback depends on them. Do not destroy the shared bootstrap bucket or KMS key while any Terraform state depends on them.

## References

- [ECR module documentation](../modules/ecr/README.md)
- [Terraform S3 backend](https://developer.hashicorp.com/terraform/language/backend/s3)
- [AWS ECR lifecycle policies](https://docs.aws.amazon.com/AmazonECR/latest/userguide/LifecyclePolicies.html)
- [AWS ECR image scanning](https://docs.aws.amazon.com/AmazonECR/latest/userguide/image-scanning.html)

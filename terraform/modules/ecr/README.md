# SecureLink — ECR Module

This reusable Terraform module creates a private Amazon ECR repository for a SecureLink service. The registry root calls it for the API, worker and dashboard.

## Security and cost decisions

| Control | Purpose |
| --- | --- |
| AES256 encryption | Encrypts images at rest without the additional cost of a customer-managed KMS key. |
| Immutable tags | Prevents existing image tags being overwritten. Use a unique build tag and deploy by digest. |
| Scan on push | Requests vulnerability scanning when an image is published. |
| `force_delete = false` | Prevents deletion of a non-empty repository through this Terraform resource. |
| `prevent_destroy = true` | Protects against accidental Terraform destruction or replacement. |
| Optional lifecycle policy | Controls image storage growth while allowing retention to be reviewed before activation. |

The module does not create a repository policy or store registry credentials. Access is controlled separately through IAM; the registry root configures the AWS provider and remote state.

## Usage

From the registry root:

```hcl
module "ecr" {
  source = "../modules/ecr"

  for_each = toset(["api", "worker", "dashboard"])

  repository_name         = "securelink/${each.key}"
  enable_lifecycle_policy = false

  tags = {
    Project   = "SecureLink"
    ManagedBy = "Terraform"
  }
}
```

This creates `securelink/api`, `securelink/worker` and `securelink/dashboard`.

Import any existing repository into the correct module instance before applying. Review existing settings and lifecycle policies first. Encryption configuration changes can require replacement; stop if Terraform proposes recreating an existing repository. The deletion safeguards do not prevent all console or API changes or protect a resource whose lifecycle configuration has been removed.

## Inputs

| Name | Type | Default | Description |
| --- | --- | --- | --- |
| `repository_name` | string | Required | Valid private ECR repository name. |
| `enable_lifecycle_policy` | bool | `false` | Enables automatic image expiration. |
| `retained_image_count` | number | `20` | Image count targeted by the optional policy. |
| `untagged_retention_days` | number | `7` | Retention threshold for untagged images. |
| `tags` | map(string) | `{}` | Common resource tags from the root module. |

## Outputs

| Name | Purpose |
| --- | --- |
| `repository_name` | AWS CLI publishing and repository management. |
| `repository_arn` | Resource identifier for scoped IAM policies. |
| `repository_url` | Image location for Docker, CI/CD and ECS. |
| `lifecycle_policy_preview` | Candidate lifecycle policy JSON; not an executed AWS preview. |

## Image retention and rollback

Automatic cleanup is disabled by default. When enabled, the policy targets untagged images older than seven days since push and images beyond the newest 20, unless the caller overrides the inputs. The second rule targets any tag status, so tagged production releases can also expire.

ECR counts images/manifests, not Git commits. Multi-platform indexes and associated artifacts can affect image counts and expiration. ECR does not automatically protect the images used by ECS task definitions.

Before enabling cleanup:

1. Inventory existing lifecycle policies and deliberately import any policy being brought under Terraform management.
2. Run an ECR lifecycle-policy preview using the candidate JSON.
3. Review the exact image digests, including deployed and rollback releases.
4. Enable cleanup only when the retention strategy preserves the required images, and reassess it as deployments accumulate.

Disabling the managed policy later removes that policy, not images already deleted. Disabling the module's policy does not remove a separate policy that is outside its Terraform state.

## Vulnerability scanning and deployment

Scan-on-push requests a scan; it is not a vulnerability gate. Registry-level scanning settings may affect behaviour and are not managed here.

The future CI/CD pipeline will check scan findings and the exact release image before deployment, using a defined severity threshold. ECS should deploy by digest for traceability and rollback. Image publishing and ECS image pulling will use separate least-privilege IAM roles, with short-lived credentials for GitHub Actions.

For this project, AES256 is sufficient for container image encryption. Terraform state uses a separate customer-managed KMS key because of its sensitive contents and greater key-control requirements. Neither encryption choice replaces IAM access control or image scanning.

## Requirements and status

- Terraform >= 1.10.0.
- AWS provider >= 6.0; the registry root constrains the provider to the 6.x series.

The registry root uses this module for all three deployed repositories. See the
[registry verification record](../../registry/README.md#verification-checklist)
for the reported deployment and checks. Image publishing, scan verification,
and lifecycle-policy preview remain pending.

## References

- [Terraform AWS ECR repository resource](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/ecr_repository)
- [ECR lifecycle policies](https://docs.aws.amazon.com/AmazonECR/latest/userguide/LifecyclePolicies.html)
- [Preview an ECR lifecycle policy](https://docs.aws.amazon.com/AmazonECR/latest/userguide/lpp_creation.html)

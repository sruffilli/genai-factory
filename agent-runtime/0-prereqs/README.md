# Agent Runtime / Prerequisites

This stage is part of the `Agent Runtime` factory.

It performs the following tasks:

- Sets up GCP projects.
- Activates the required APIs.
- Creates service accounts.
- Grants required roles to identities (users, service agents, and service accounts).
- Creates the required networking stack by default (this can be disabled). The stack typically includes a host project, a Shared VPC, subnets, firewall policies and rules, and DNS response policies.

This stage leverages the Cloud Foundation Fabric [project-factory module](https://github.com/GoogleCloudPlatform/cloud-foundation-fabric/tree/master/modules/project-factory).

The [host](data/projects/host.yaml) and [service](data/projects/service-01.yaml) YAML files contain the definition of these resources.

## Required roles

To execute this stage, you need these roles:

- `roles/resourcemanager.projectCreator` on the organization or folder where you will create the project.
- `roles/billing.user` on the billing account you wish to use.

Alternatively, you can grant the more permissive `roles/owner` role on the organization or folder.

You must also grant yourself `roles/compute.xpnAdmin` on the organization or folder, because this stage attaches the service project to the Shared VPC host project (whether it creates the host project or uses an existing `networking_config.host_project_id`). When reusing an existing host project (`networking_config.create = false`), you also need permission to add the additive IAM bindings declared under `shared_vpc_service_config` on that host project.

## Deploy the stage

```shell
cp terraform.tfvars.sample terraform.tfvars

# Replace prefix, billing account and parent.

terraform init
terraform apply
```

You should now see the `providers.tf` and `terraform.auto.tfvars` files in the [1-apps folder](../1-apps/README.md). Enter the [1-apps folder](../1-apps/README.md) to proceed with the deployment.

## Manage prerequisites independently

Skip this stage if you prefer to create the prerequisites using your own workflow.

This factory integrates seamlessly with the latest version of [Fabric FAST](https://github.com/GoogleCloudPlatform/cloud-foundation-fabric/tree/master/fast). You can leverage the Shared VPCs created in your networking stage and the projects created in your project factory.

Alternatively, use your own tooling to create these resources.

In either case, start from [service-01.yaml](data/projects/service-01.yaml). It uses `_self_` references so you can rename the file freely, and declares its Shared VPC attachment and additive host-project IAM under `shared_vpc_service_config` instead of relying on [host.yaml](data/projects/host.yaml). When dropping it into FAST `2-project-factory` (requires Fabric `v61.0.0` or later for `context.condition_vars` in `defaults.yaml`):

- Omit `host.yaml` (FAST `2-networking` already owns the host project) and update `shared_vpc_service_config.host_project` to your FAST host project key (for example `$project_ids:net-0`), or map `context.project_ids.host`.
- Provide `context.condition_vars.networking_config` in FAST `defaults.yaml` (or via `var.context.condition_vars`) so the `compute.restrictSharedVpcSubnetworks` org policy resolves (or remove that policy if managed at the folder/org level):

```yaml
context:
  condition_vars:
    networking_config:
      host_project_id: my-host-project-id
      region: europe-west1
      subnet_name: my-subnet
```

- Set `parent` to your target folder (or place the file under `folders/<path>/` so FAST derives it automatically).
- Add a `roles/iam.serviceAccountTokenCreator` binding under `service_accounts.iac-rw.iam` for the operators or automation principal deploying `1-apps` (`0-prereqs` grants this only to the active caller via Terraform).
- Ensure your FAST `2-project-factory` identity holds delegated rights to grant `roles/dns.peer` on the networking folder (added in `cloud-foundation-fabric` PR `#4528`, post-`v61.0.0`, for the `classic` and `hardened` datasets).

Remember, in this case you will need to input your VPC and subnet ids (and optionally the network attachment id, if you pre-create it instead of letting `1-apps` create one in the service project) in the `terraform.auto.tfvars` used by [1-apps](../1-apps/README.md).

## Create the service project only

You can create the service project only, and do not create the networking stack by using this configuration:

```hcl
networking_config = {
  create          = false
  host_project_id = "my-existing-host-project-id"
  # Optional: omit to let 1-apps create the attachment in the service project.
  network_attachment_name = "my-na"
  subnet = {
    name = "my-existing-subnet"
  }
  subnet_proxy_only = {
    name = "my-existing-proxy-only-subnet"
  }
  vpc_name = "my-existing-network"
}
```

This is useful if your networking stack (shared VPC, subnet, network attachment, proxy) are created and managed by someone else, outside the factory. This stage still attaches the service project to `networking_config.host_project_id` and creates the additive host-project IAM bindings from `shared_vpc_service_config`.

## Reuse an existing service project

To adopt an existing service project instead of creating a new one, set `project_config.project_reuse` (for example `{ use_data_source = true }`, or `{ use_data_source = false, attributes = { name = "...", number = 123456789012 } }`). Project-level IAM in [service-01.yaml](data/projects/service-01.yaml) is additive (`iam_by_principals_additive` and `iam_bindings_additive`), so existing IAM members on the reused project are preserved.

The reused project ID must match `<prefix>-gf-ar-0` unless you change `name` (and set `prefix: null`) in `service-01.yaml`. Note that `service-01.yaml` also declares the project-level `compute.restrictSharedVpcSubnetworks` org policy, which requires `roles/orgpolicy.policyAdmin` (or remove that block if managed externally).
<!-- BEGIN TFDOC -->
## Variables

| name | description | type | required | default |
|---|---|:---:|:---:|:---:|
| [prefix](variables.tf#L63) | The name prefix to use for resources with a globally unique name. | <code>string</code> | ✓ |  |
| [project_config](variables.tf#L69) | The project configuration. Set project_reuse to adopt an existing service project. | <code title="object&#40;&#123;&#10;  billing_account_id &#61; optional&#40;string&#41;&#10;  parent             &#61; optional&#40;string&#41;&#10;  project_reuse &#61; optional&#40;object&#40;&#123;&#10;    attributes &#61; optional&#40;object&#40;&#123;&#10;      name             &#61; string&#10;      number           &#61; number&#10;      services_enabled &#61; optional&#40;list&#40;string&#41;, &#91;&#93;&#41;&#10;    &#125;&#41;&#41;&#10;    use_data_source &#61; optional&#40;bool, true&#41;&#10;  &#125;&#41;&#41;&#10;&#125;&#41;">object&#40;&#123;&#8230;&#125;&#41;</code> | ✓ |  |
| [enable_deletion_protection](variables.tf#L15) | Whether deletion protection should be enabled. | <code>bool</code> |  | <code>true</code> |
| [enable_iac_sa_impersonation](variables.tf#L22) | Whether the user running this module should be granted serviceAccountTokenCreator on the IaC service account. | <code>bool</code> |  | <code>true</code> |
| [networking_config](variables.tf#L28) | The networking configuration. | <code title="object&#40;&#123;&#10;  create                  &#61; optional&#40;bool, true&#41;&#10;  host_project_id         &#61; optional&#40;string, &#34;prj-host-0&#34;&#41;&#10;  network_attachment_name &#61; optional&#40;string&#41;&#10;  proxy_config &#61; optional&#40;object&#40;&#123;&#10;    ip_address &#61; optional&#40;string, &#34;10.0.0.100&#34;&#41;&#10;    port       &#61; optional&#40;number, 443&#41;&#10;    policy_rules &#61; optional&#40;map&#40;object&#40;&#123;&#10;      priority        &#61; number&#10;      session_matcher &#61; string&#10;      allow           &#61; optional&#40;bool, true&#41;&#10;      &#125;&#41;&#41;, &#123;&#10;      host-0 &#61; &#123;&#10;        priority        &#61; 1000&#10;        allow           &#61; true&#10;        session_matcher &#61; &#34;host&#40;&#41; &#61;&#61; &#39;api.frankfurter.dev&#39;&#34;&#10;      &#125;&#10;    &#125;&#41;&#10;  &#125;&#41;, &#123;&#125;&#41;&#10;  subnet &#61; optional&#40;object&#40;&#123;&#10;    ip_cidr_range &#61; optional&#40;string, &#34;10.0.0.0&#47;24&#34;&#41;&#10;    name          &#61; optional&#40;string, &#34;sub-0&#34;&#41;&#10;  &#125;&#41;, &#123;&#125;&#41;&#10;  subnet_proxy_only &#61; optional&#40;object&#40;&#123;&#10;    ip_cidr_range &#61; optional&#40;string, &#34;10.20.0.0&#47;24&#34;&#41;&#10;    name          &#61; optional&#40;string, &#34;proxy-only-sub-0&#34;&#41;&#10;  &#125;&#41;, &#123;&#125;&#41;&#10;  vpc_name &#61; optional&#40;string, &#34;net-0&#34;&#41;&#10;&#125;&#41;">object&#40;&#123;&#8230;&#125;&#41;</code> |  | <code>&#123;&#125;</code> |
| [region](variables.tf#L100) | The GCP region where to deploy the resources. | <code>string</code> |  | <code>&#34;europe-west1&#34;</code> |

## Outputs

| name | description | sensitive |
|---|---|:---:|
| [buckets](outputs.tf#L87) | Created buckets. |  |
| [networking_config](outputs.tf#L92) | The networking configuration. |  |
| [projects](outputs.tf#L97) | Created projects. |  |
| [region](outputs.tf#L102) | The region where to create the resources. |  |
| [service_accounts](outputs.tf#L107) | Created service accounts. |  |
<!-- END TFDOC -->

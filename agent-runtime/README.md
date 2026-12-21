# Agent Runtime Factory

The factory deploys a [Gemini Enterprise Agent Platform (GEAP) Agent Runtime](https://docs.cloud.google.com/agent-builder/agent-engine/overview), formerly known as Vertex AI Agent Engine (or Reasoning Engine).

![Architecture Diagram](./diagram.png)

## Applications

After the [1-apps](1-apps/README.md) deployment finishes, the Terraform output will print the commands to interact with the agent.

## Core Components

The deployment includes:

- The **agent**, that privately access resources in your VPC.
- An **agent identity**, the IAM principal your agent runs as.
- **Firestore** to store ADK sessions and A2A tasks.

- By default, a **host project**, a **shared VPC**, a subnet, private Google APIs routes, DNS policies, Secure Web Proxy (SWP) and Cloud NAT so that the agent can privately access your resources and the Internet (through the proxy). Optionally, you can use your own host project and shared VPCs. The PSC Network Attachment is created by `1-apps` inside the service project unless an existing `network_attachment_id` is passed.

- A **service project** with all the necessary APIs, service accounts, permissions set.

## Govern the agent traffic with Agent Gateway

An Agent Runtime can send its traffic through an [Agent Gateway](https://docs.cloud.google.com/gemini-enterprise-agent-platform/govern/gateways/agent-gateway-overview), which resolves destinations against Agent Registry and authorizes every call. Deploy the gateways with the [ge-agent-platform](../ge-agent-platform/README.md) factory, then pass their ids to `var.agent_gateway_ids` in [1-apps](1-apps/README.md). If `agent-runtime` runs in a different project from `ge-agent-platform`, add the `agent-runtime` project number to `var.agent_gateway_config.consumer_project_numbers` in `ge-agent-platform/1-apps` so the Vertex AI service agent can inspect the gateway during deployment.

## Source code deployment

By default, the factory deploys your code by using *Agent Runtime source based deployments*.
This means the agent expects a *tar.gz package*, containing your agent definition and your *requirements.txt* file.
This is the most recent way of deploying code in Agent Runtime and we believe this is what most of users need to use.

In case of need, the underlying Agent Runtime module also supports other ways of deploying the code.
You can find instructions directly on the [Cloud Foundation Fabric website](https://github.com/GoogleCloudPlatform/cloud-foundation-fabric/tree/master/modules/geap-agent-runtime#serialized-object-deployment).

## Firestore as a memory store

We use [Firestore](https://firebase.google.com/docs/firestore) as the default store for ADK sessions and A2A tasks.
We need this to avoid eventual consistency issues when the containers scale out.
Also, this is the tool that users most commonly use in production.
You can swap it with your own database. In this case, you'll need to remove the Firestore instantiation from Terraform and update the applications code.

## Protect access to the agent by using VPC-SC

You can protect your agent with *VPC-SC* by restricting access to the `aiplatform.googleapis.com` API.
Setting up VPC-SC is a foundational building block and it's outside the scope of this factory.

## Apply the factory

- Enter the [0-prereqs](0-prereqs/README.md) folder and follow the instructions to setup your GCP project, service accounts and permissions
- Go to the [1-apps](1-apps/README.md) folder and follow the instructions to deploy the agent

## Teardown

Disable deletion protection in each `1-apps` stage before destroying (`terraform apply -var="enable_deletion_protection=false"`), then destroy stages in strict reverse order:

1. `agent-runtime/1-apps`
2. `ge-agent-platform/1-apps` (if deployed)
3. Networking add-ons such as Secure Web Proxy (SWP) and regional endpoint (`.rep`) stages (when using FAST)
4. `2-project-factory` (or each factory's `0-prereqs` in standalone deployments)
5. `2-networking` (when using FAST)

Keep these teardown caveats in mind:

- **Generated output files are removed on destroy:** When `ge-agent-platform/1-apps` writes `ge-agent-platform-1-apps.auto.tfvars.json` through `var.outputs_path`, Terraform manages it as a `local_file` and deletes it during `terraform destroy`. FAST stages such as `2-networking` and `2-project-factory` delete their generated `*.auto.tfvars.json` files the same way. Destroy downstream stages first, or copy the file aside and pass it via `-var-file` before tearing down out of order.
- **PSC-I network attachment HTTP `412` on delete:** Both `agent-runtime/1-apps`'s default attachment (created when `var.agent_gateway_ids` and `var.network_attachment_id` are unset) and `ge-agent-platform/1-apps`'s `agw_network_attachment` live in their respective service projects (`var.project_id`), so deleting the service project cleans them up and isolates host VPC teardown. However, any PSC-I attachment (whether in a service project or passed as a custom host-project `var.network_attachment_id`) can still fail `terraform destroy` with HTTP `412` (`Network Attachment with connected endpoints cannot be deleted`) if lingering `ACCEPTED` endpoints remain after the Reasoning Engine or Agent Gateway (the producer side; the VPC and network attachment are the consumer side) is deleted. Adding a producer tenant project to `producer_reject_lists` only blocks new connections and does **not** disconnect already-`ACCEPTED` endpoints (and `ACCEPT_AUTOMATIC` rejects `producer_reject_lists`). If lingering endpoints do not clear after waiting, remove the blocked attachment (and, if it lives in a host project being destroyed, the subnet and VPC it references) from state with `terraform state rm`, re-run `terraform destroy`, and let deletion of the owning project clean up the remaining attachment.
- **Firestore database retention:** `agent-runtime/1-apps` uses the default `deletion_policy = "ABANDON"` on `module.firestore` even when `enable_deletion_protection = false`. Running `terraform destroy` removes the database from Terraform state while leaving it intact in the service project. Delete it manually if you keep the project, or delete the service project.

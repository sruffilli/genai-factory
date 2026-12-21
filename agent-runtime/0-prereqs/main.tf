# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

locals {
  _effective_user_identity = coalesce(
    try(data.google_client_openid_userinfo.me[0].email, null),
    "tests@automation.com"
  )
  _effective_user_member = format(
    "%s:%s",
    endswith(local._effective_user_identity, ".gserviceaccount.com")
    ? "serviceAccount"
    : "user",
    local._effective_user_identity
  )
  _host_project_id = (
    var.networking_config.create
    ? module.host_project[0].project_ids["host"]
    : var.networking_config.host_project_id
  )
  _project_defaults = {
    billing_account = var.project_config.billing_account_id
    parent          = var.project_config.parent
    prefix          = var.prefix
    bucket = {
      force_destroy = !var.enable_deletion_protection
    }
    locations = {
      storage = var.region
    }
  }
}

moved {
  from = module.projects.module.projects["host"]
  to   = module.host_project[0].module.projects["host"]
}

moved {
  from = module.projects.module.projects-iam["host"]
  to   = module.host_project[0].module.projects-iam["host"]
}

moved {
  from = module.vpc[0].google_compute_shared_vpc_host_project.shared_vpc_host[0]
  to   = module.host_project[0].module.projects-iam["host"].google_compute_shared_vpc_host_project.shared_vpc_host[0]
}

# Managed separately so host.yaml enables Shared VPC before service-01.yaml
# attaches to it (project-factory runs both in one projects-iam for_each).
module "host_project" {
  count         = var.networking_config.create ? 1 : 0
  source        = "github.com/GoogleCloudPlatform/cloud-foundation-fabric//modules/project-factory?ref=v61.0.0"
  data_defaults = local._project_defaults
  factories_config = {
    basepath = "./data"
    exclusions = {
      projects = ["service-01"]
    }
    paths = {
      projects = "projects"
    }
  }
}

module "projects" {
  source = "github.com/GoogleCloudPlatform/cloud-foundation-fabric//modules/project-factory?ref=v61.0.0"
  data_defaults = merge(local._project_defaults, {
    project_reuse = var.project_config.project_reuse
  })
  factories_config = {
    basepath = "./data"
    exclusions = {
      projects = ["host"]
    }
    paths = {
      projects = "projects"
    }
  }
  context = {
    condition_vars = {
      networking_config = {
        host_project_id = local._host_project_id
        region          = var.region
        subnet_name     = var.networking_config.subnet.name
      }
    }
    project_ids = {
      host = local._host_project_id
    }
  }
  # Ensure Shared VPC host enablement completes before service project
  # attachment when both are managed by this stage.
  depends_on = [module.host_project]
}

data "google_client_openid_userinfo" "me" {
  count = var.enable_iac_sa_impersonation ? 1 : 0
}

resource "google_service_account_iam_member" "me_sa_token_creator" {
  count              = var.enable_iac_sa_impersonation ? 1 : 0
  service_account_id = module.projects.service_accounts["service-01/iac-rw"].id
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = local._effective_user_member
}

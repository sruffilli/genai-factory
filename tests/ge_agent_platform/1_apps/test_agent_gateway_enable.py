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
"""Plan-time tests for optional Agent Gateway (agent_gateway_config.enable)."""

import collections
import collections.abc
import json
import os
from pathlib import Path

import pytest
import tftest

from tests.fixtures import _prepare_root_module

REPO_ROOT = Path(__file__).resolve().parents[3]
MODULE_DIR = REPO_ROOT / "ge-agent-platform/1-apps"

NETWORKING_CONFIG = {
    "subnet":
        "projects/test-gf-geap-hp-0/regions/europe-west1/subnetworks/sub-0",
    "vpc":
        "projects/test-gf-geap-hp-0/global/networks/net-0",
}

GATEWAY_RESOURCE_TYPES = {
    "google_compute_network_attachment",
    "google_iam_project_access_policy",
    "google_iam_projects_policy_binding",
    "google_network_security_authz_policy",
    "google_network_services_agent_connectivity_template",
    "google_network_services_agent_gateway",
    "google_network_services_authz_extension",
}


@pytest.fixture(scope="module")
def initialized_tf() -> collections.abc.Iterator[tftest.TerraformTest]:
  """Prepares 1-apps in a temp directory and runs terraform/tofu init once."""
  with _prepare_root_module(MODULE_DIR) as stage_dir:
    tf = tftest.TerraformTest(
        stage_dir,
        binary=os.environ.get("TERRAFORM", "terraform"),
    )
    tf.setup(upgrade=True)
    try:
      yield tf
    finally:
      del tf


def _collect_resources(plan: tftest.TerraformPlanOutput) -> dict[str, dict]:
  resources = {}
  queue = collections.deque([plan.root_module])
  while queue:
    node = queue.popleft()
    for resource in node.get("resources", []):
      resources[resource["address"]] = resource
    for child in node.get("child_modules", []):
      queue.append(child)
  return resources


@pytest.mark.parametrize(
    ("case_id", "overrides", "expected_error"),
    [
        (
            "enabled_default_missing_networking",
            {},
            "The networking_config must be set when agent_gateway_config.enable is true.",
        ),
        (
            "enabled_explicit_null_networking",
            {
                "agent_gateway_config": {
                    "enable": True
                },
                "networking_config": None,
            },
            "The networking_config must be set when agent_gateway_config.enable is true.",
        ),
        (
            "disabled_with_consumer_projects",
            {
                "agent_gateway_config": {
                    "consumer_project_numbers": ["123456789012"],
                    "enable": False,
                },
            },
            "Cannot set 'consumer_project_numbers' when 'agent_gateway_config.enable' is false.",
        ),
        (
            "disabled_with_gateway_model_armor",
            {
                "agent_gateway_config": {
                    "egress": {
                        "model_armor_config": {
                            "enable": True
                        }
                    },
                    "enable": False,
                },
            },
            "Cannot enable 'egress.model_armor_config' when 'agent_gateway_config.enable' is false.",
        ),
        (
            "disabled_with_access_policies",
            {
                "agent_gateway_config": {
                    "enable": False
                },
                "access_policies": {
                    "agw-geap": {
                        "rules": {
                            "allow-all": {
                                "principals": ["group:test@example.com"],
                                "registry": True,
                            },
                        },
                    },
                },
            },
            "Cannot set 'access_policies' when 'agent_gateway_config.enable' is false.",
        ),
        (
            "disabled_with_service_access_policy_rules",
            {
                "agent_gateway_config": {
                    "enable": False
                },
                "agent_registry_services": {
                    "test-svc": {
                        "url": "https://service.example.com",
                        "access_policy_rules": {
                            "allow-test": {
                                "principals": ["group:test@example.com"],
                            },
                        },
                    },
                },
            },
            "Cannot set service 'access_policy_rules' when 'agent_gateway_config.enable' is false.",
        ),
    ],
)
def test_invalid_agent_gateway_enable_combinations_rejected(
    initialized_tf: tftest.TerraformTest,
    tmp_path: Path,
    case_id: str,
    overrides: dict,
    expected_error: str,
) -> None:
  tfvars = {
      "location": "eu",
      "name": "agw-geap",
      "number": "1234567890",
      "project_id": "test-gf-geap-0",
      "region": "europe-west1",
      **overrides,
  }
  tfvars_path = tmp_path / f"{case_id}.tfvars.json"
  tfvars_path.write_text(json.dumps(tfvars))

  with pytest.raises(tftest.TerraformTestError) as exc_info:
    initialized_tf.plan(output=False, tf_var_file=[tfvars_path])

  message = " ".join(" ".join(str(a) for a in exc_info.value.args).split())
  assert expected_error in message


def test_disabled_gateway_skips_gateway_and_preserves_outputs(
    initialized_tf: tftest.TerraformTest,
    tmp_path: Path,
) -> None:
  tfvars = {
      "agent_gateway_config": {
          "enable": False
      },
      "gemini_enterprise_apps": {
          "search": {
              "assistant": {
                  "model_armor": {
                      "enable": True
                  },
              },
              "engine": {
                  "display_name": "Search"
              },
          },
          "custom-gw": {
              "egress_agent_gateway":
                  "projects/test-other-0/locations/europe-west1/agentGateways/shared",
              "engine": {
                  "display_name": "Custom GW"
              },
          },
      },
      "agent_registry_services": {
          "catalog-api": {
              "display_name": "Catalog API",
              "url": "https://catalog.example.com",
          },
      },
      "location": "eu",
      "name": "agw-geap",
      "number": "1234567890",
      "project_id": "test-gf-geap-0",
      "region": "europe-west4",
  }
  tfvars_path = tmp_path / "disabled_full.tfvars.json"
  tfvars_path.write_text(json.dumps(tfvars))

  plan = initialized_tf.plan(output=True, tf_var_file=[tfvars_path])
  resources = _collect_resources(plan)
  planned_types = {r["type"] for r in resources.values()}

  assert planned_types.isdisjoint(GATEWAY_RESOURCE_TYPES)
  assert not any(
      a.startswith("google_project_iam_member.agw_consumer_viewer[")
      for a in resources)
  assert 'terraform_data.app_agent_gateway_patch["search"]' not in resources
  assert 'terraform_data.app_agent_gateway_patch["custom-gw"]' in resources
  assert ('google_model_armor_template.default["user-to-ge"]' in resources)
  assert ('google_model_armor_template.default["ge-to-user"]' in resources)
  assert ('google_model_armor_template.default["agent-gateway-to-external"]'
          not in resources)
  assert (resources[
      'google_agent_registry_service.agent_registry_services["catalog-api"]']
          ["values"]["location"] == "europe-west4")

  outputs = plan.get("planned_values", {}).get("outputs", {})
  assert outputs["access_policy_ids"]["value"] == {}
  assert outputs["policy_binding_ids"]["value"] == {}
  assert outputs["agent_gateway_ids"]["value"] == {"egress": None}
  assert outputs["agent_connectivity_template_ids"]["value"] == {"egress": None}


def test_disabled_gateway_allows_networking_config_present(
    initialized_tf: tftest.TerraformTest,
    tmp_path: Path,
) -> None:
  tfvars = {
      "agent_gateway_config": {
          "enable": False
      },
      "location": "eu",
      "name": "agw-geap",
      "networking_config": NETWORKING_CONFIG,
      "number": "1234567890",
      "project_id": "test-gf-geap-0",
      "region": "europe-west1",
  }
  tfvars_path = tmp_path / "disabled_with_net.tfvars.json"
  tfvars_path.write_text(json.dumps(tfvars))

  plan = initialized_tf.plan(output=True, tf_var_file=[tfvars_path])
  resources = _collect_resources(plan)
  assert resources == {}

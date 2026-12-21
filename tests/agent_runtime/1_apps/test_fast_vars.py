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
"""Plan-time tests for FAST network_attachment_ids and service_accounts."""

import collections.abc
import json
import os
from pathlib import Path
import typing

import pytest
import tftest

from tests.fixtures import _prepare_root_module

REPO_ROOT = Path(__file__).resolve().parents[3]
MODULE_DIR = REPO_ROOT / "agent-runtime/1-apps"
ATTACHMENT_ID = ("projects/my-net-project-id/regions/europe-west1/"
                 "networkAttachments/ar-ew1")
CUSTOM_ATTACHMENT_ID = ("projects/my-net-project-id/regions/europe-west1/"
                        "networkAttachments/custom-ew1")
SA_EMAIL = "iac-rw@my-project-id.iam.gserviceaccount.com"
FAST_SA = {
    "prod-ar-0/iac-rw": {
        "email": SA_EMAIL,
        "iam_email": f"serviceAccount:{SA_EMAIL}",
        "id": f"projects/my-project-id/serviceAccounts/{SA_EMAIL}",
    }
}
_TEST_OUTPUTS_TF = """
output "_test_network_attachment_id" {
  value = local.network_attachment_id
}

output "_test_service_account_emails" {
  value = local.service_account_emails
}
"""


def _base_tfvars() -> dict[str, typing.Any]:
  return {
      "name": "test-agent",
      "networking_config": {
          "subnet": "main/europe-west1/main-default",
          "vpc": "$networks:main",
      },
      "number": "123456789012",
      "prefix": "test",
      "project_id": "my-project-id",
      "proxy_config": {
          "ip_address": "10.0.0.100",
          "port": 443
      },
      "region": "europe-west1",
      "service_account_emails": {
          "service-01/iac-rw": SA_EMAIL
      },
      "subnet_self_links": {
          "main": {
              "europe-west1/main-default":
                  ("projects/my-net-project-id/regions/europe-west1/"
                   "subnetworks/main-default")
          }
      },
      "vpc_self_links": {
          "main": ("https://www.googleapis.com/compute/v1/"
                   "projects/my-net-project-id/global/networks/main-0")
      },
  }


def _find_resource(plan: tftest.TerraformPlanOutput,
                   address: str) -> typing.Any:
  queue = [plan.root_module]
  while queue:
    mod = queue.pop(0)
    for res in mod.get("resources", []):
      if res.get("address") == address:
        return res
    queue.extend(mod.get("child_modules", []))
  return None


@pytest.fixture(scope="module")
def initialized_tf() -> collections.abc.Iterator[tftest.TerraformTest]:
  """Prepares 1-apps with test-only local outputs and runs init once."""
  with _prepare_root_module(MODULE_DIR) as stage_dir:
    (stage_dir / "_test_fast_outputs.tf").write_text(_TEST_OUTPUTS_TF)
    tf = tftest.TerraformTest(
        stage_dir,
        binary=os.environ.get("TERRAFORM", "terraform"),
    )
    tf.setup(upgrade=True)
    try:
      yield tf
    finally:
      del tf


@pytest.mark.parametrize(
    ("case_id", "overrides", "expected_attachment", "expect_created"),
    [
        (
            "bare_fast_key",
            {
                "network_attachment_id": "main/ar-ew1",
                "network_attachment_ids": {
                    "main": {
                        "ar-ew1": ATTACHMENT_ID
                    }
                },
            },
            ATTACHMENT_ID,
            False,
        ),
        (
            "prefixed_fast_key",
            {
                "network_attachment_id": "$psc_network_attachments:main/ar-ew1",
                "network_attachment_ids": {
                    "main": {
                        "ar-ew1": ATTACHMENT_ID
                    }
                },
            },
            ATTACHMENT_ID,
            False,
        ),
        (
            "full_id_passthrough_empty_fast_map",
            {
                "network_attachment_id": CUSTOM_ATTACHMENT_ID,
                "network_attachment_ids": {
                    "main": {}
                },
            },
            CUSTOM_ATTACHMENT_ID,
            False,
        ),
        (
            "null_attachment_leaf_passes_through_bare",
            {
                "network_attachment_id": "main/ar-ew1",
                "network_attachment_ids": {
                    "main": {
                        "ar-ew1": None
                    }
                },
            },
            "main/ar-ew1",
            False,
        ),
        (
            "null_attachment_leaf_passes_through_prefixed",
            {
                "network_attachment_id": "$psc_network_attachments:main/ar-ew1",
                "network_attachment_ids": {
                    "main": {
                        "ar-ew1": None
                    }
                },
            },
            "$psc_network_attachments:main/ar-ew1",
            False,
        ),
        (
            "null_vpc_attachment_map_creates_local",
            {
                "network_attachment_ids": {
                    "main": None
                },
            },
            "$psc_network_attachments:test-agent",
            True,
        ),
        (
            "agent_gateway_with_null_attachment_id",
            {
                "agent_gateway_ids": {
                    "egress": ("projects/my-project-id/locations/europe-west1/"
                               "agentGateways/egress-gw")
                },
                "network_attachment_ids": {
                    "main": {
                        "ar-ew1": ATTACHMENT_ID
                    }
                },
            },
            None,
            False,
        ),
    ],
)
def test_network_attachment_id_resolution(
    initialized_tf: tftest.TerraformTest,
    tmp_path: Path,
    case_id: str,
    overrides: dict[str, typing.Any],
    expected_attachment: str | None,
    expect_created: bool,
) -> None:
  tfvars = _base_tfvars()
  tfvars.update(overrides)
  tfvars_path = tmp_path / f"{case_id}.tfvars.json"
  tfvars_path.write_text(json.dumps(tfvars))

  plan = initialized_tf.plan(output=True, tf_var_file=[tfvars_path])
  outputs = plan.get("planned_values", {}).get("outputs", {})
  assert outputs["_test_network_attachment_id"].get(
      "value") == expected_attachment

  created = _find_resource(
      plan, "google_compute_network_attachment.network_attachment[0]")
  assert (created is not None) is expect_created

  if not expect_created and expected_attachment is not None:
    engine = _find_resource(
        plan, "module.agent.google_vertex_ai_reasoning_engine.unmanaged[0]")
    psc = engine["values"]["spec"][0]["deployment_spec"][0][
        "psc_interface_config"][0]
    assert psc["network_attachment"] == expected_attachment


@pytest.mark.parametrize(
    ("case_id", "service_accounts", "service_account_emails", "expected_email"),
    [
        (
            "fast_key_resolved",
            FAST_SA,
            {
                "service-01/iac-rw": "prod-ar-0/iac-rw"
            },
            SA_EMAIL,
        ),
        (
            "standalone_literal_email",
            {},
            {
                "service-01/iac-rw": SA_EMAIL
            },
            SA_EMAIL,
        ),
        (
            "fast_map_present_literal_email_passthrough",
            FAST_SA,
            {
                "service-01/iac-rw":
                    ("custom-rw@my-project-id.iam.gserviceaccount.com")
            },
            "custom-rw@my-project-id.iam.gserviceaccount.com",
        ),
    ],
)
def test_service_account_email_resolution(
    initialized_tf: tftest.TerraformTest,
    tmp_path: Path,
    case_id: str,
    service_accounts: dict[str, typing.Any],
    service_account_emails: dict[str, str],
    expected_email: str,
) -> None:
  tfvars = _base_tfvars()
  tfvars["service_accounts"] = service_accounts
  tfvars["service_account_emails"] = service_account_emails
  tfvars_path = tmp_path / f"{case_id}.tfvars.json"
  tfvars_path.write_text(json.dumps(tfvars))

  plan = initialized_tf.plan(output=True, tf_var_file=[tfvars_path])
  outputs = plan.get("planned_values", {}).get("outputs", {})
  assert outputs["_test_service_account_emails"]["value"] == {
      "service-01/iac-rw": expected_email
  }
  cmd_refs = (plan.get("configuration", {}).get("root_module", {}).get(
      "outputs", {}).get("commands", {}).get("expression",
                                             {}).get("references", []))
  assert "local.service_account_emails" in cmd_refs

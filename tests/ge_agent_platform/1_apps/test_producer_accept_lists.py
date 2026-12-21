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
"""Plan-time validation tests for agent_gateway_config producer_accept_lists."""

import collections.abc
import json
import os
from pathlib import Path

import pytest
import tftest

from tests.fixtures import _prepare_root_module

REPO_ROOT = Path(__file__).resolve().parents[3]
MODULE_DIR = REPO_ROOT / "ge-agent-platform/1-apps"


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


@pytest.mark.parametrize(
    ("case_id", "producer_accept_lists"),
    [
        ("empty_string", [""]),
        ("null_element", [None]),
        ("whitespace_only", ["   "]),
        ("leading_space", [" m0000000000000000p-tp"]),
        ("internal_space", ["my project"]),
        ("mixed_valid_and_empty", ["m0000000000000000p-tp", ""]),
    ],
)
def test_invalid_producer_accept_lists_rejected_at_plan(
    initialized_tf: tftest.TerraformTest,
    tmp_path: Path,
    case_id: str,
    producer_accept_lists: list[str | None],
) -> None:
  tfvars_path = tmp_path / f"{case_id}.tfvars.json"
  tfvars = {
      "agent_gateway_config": {
          "egress": {
              "networking": {
                  "producer_accept_lists": producer_accept_lists,
              },
          },
      },
      "name": "agw-geap",
      "networking_config": {
          "subnet":
              "projects/test-gf-geap-hp-0/regions/europe-west1/subnetworks/sub-0",
          "vpc":
              "projects/test-gf-geap-hp-0/global/networks/net-0",
      },
      "number": "1234567890",
      "project_id": "test-gf-geap-0",
      "region": "europe-west1",
  }
  tfvars_path.write_text(json.dumps(tfvars))

  with pytest.raises(tftest.TerraformTestError) as exc_info:
    initialized_tf.plan(output=False, tf_var_file=[tfvars_path])

  assert "networking.producer_accept_lists" in str(exc_info.value)


def test_null_producer_accept_lists_defaults_to_project_id(
    initialized_tf: tftest.TerraformTest,
    tmp_path: Path,
) -> None:
  tfvars_path = tmp_path / "null_list.tfvars.json"
  tfvars = {
      "agent_gateway_config": {
          "egress": {
              "networking": {
                  "producer_accept_lists": None,
              },
          },
      },
      "name": "agw-geap",
      "networking_config": {
          "subnet":
              "projects/test-gf-geap-hp-0/regions/europe-west1/subnetworks/sub-0",
          "vpc":
              "projects/test-gf-geap-hp-0/global/networks/net-0",
      },
      "number": "1234567890",
      "project_id": "test-gf-geap-0",
      "region": "europe-west1",
  }
  tfvars_path.write_text(json.dumps(tfvars))

  plan = initialized_tf.plan(output=True, tf_var_file=[tfvars_path])
  attachment = next(r for r in plan.root_module["resources"] if r["address"] ==
                    "google_compute_network_attachment.agw_network_attachment")
  assert attachment["values"]["producer_accept_lists"] == ["test-gf-geap-0"]

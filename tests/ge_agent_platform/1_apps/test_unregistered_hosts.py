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
"""Plan-time validation tests for access_policies[*].rules[*].unregistered_hosts."""

import collections.abc
import json
import os
from pathlib import Path
from typing import Any

import pytest
import tftest

from tests.fixtures import _prepare_root_module

REPO_ROOT = Path(__file__).resolve().parents[3]
MODULE_DIR = REPO_ROOT / "ge-agent-platform/1-apps"

NON_EMPTY_ERROR = (
    "Specify at least one non-empty hostname in 'unregistered_hosts', "
    "or omit it (set to null) to leave the rule without a host filter.")
MUTUAL_EXCLUSIVITY_ERROR = (
    "Set at most one of 'agent_id', 'endpoint_id', 'mcp_server_id', "
    "'registry', or 'unregistered_hosts' per rule.")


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
    ("case_id", "rule_fields", "expected_error"),
    [
        ("empty_list", {
            "unregistered_hosts": []
        }, NON_EMPTY_ERROR),
        ("empty_string", {
            "unregistered_hosts": [""]
        }, NON_EMPTY_ERROR),
        ("null_element", {
            "unregistered_hosts": [None]
        }, NON_EMPTY_ERROR),
        (
            "mixed_null_element",
            {
                "unregistered_hosts": ["ocr.example.com", None]
            },
            NON_EMPTY_ERROR,
        ),
        (
            "conflict_registry",
            {
                "registry": True,
                "unregistered_hosts": ["ocr.example.com"]
            },
            MUTUAL_EXCLUSIVITY_ERROR,
        ),
        (
            "conflict_agent_id",
            {
                "agent_id": "partner-agent",
                "unregistered_hosts": ["ocr.example.com"],
            },
            MUTUAL_EXCLUSIVITY_ERROR,
        ),
    ],
)
def test_invalid_unregistered_hosts_rejected_at_plan(
    initialized_tf: tftest.TerraformTest,
    tmp_path: Path,
    case_id: str,
    rule_fields: dict[str, Any],
    expected_error: str,
) -> None:
  tfvars_path = tmp_path / f"{case_id}.tfvars.json"
  rule = {
      "principals": ["principal://goog/subject/user@example.com"],
      **rule_fields,
  }
  tfvars = {
      "access_policies": {
          "agw-geap": {
              "rules": {
                  "test-rule": rule
              }
          }
      },
      "name": "agw-geap",
      "networking_config": {
          "subnet":
              "projects/my-project-id/regions/europe-west1/subnetworks/sub-0",
          "vpc":
              "projects/my-project-id/global/networks/net-0",
      },
      "number": "123456789012",
      "project_id": "my-project-id",
      "region": "europe-west1",
  }
  tfvars_path.write_text(json.dumps(tfvars))

  with pytest.raises(tftest.TerraformTestError) as exc_info:
    initialized_tf.plan(output=False, tf_var_file=[tfvars_path])

  normalized = " ".join(" ".join(
      str(arg) for arg in exc_info.value.args).split())
  assert expected_error in normalized

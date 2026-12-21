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
"""Plan tests verifying Firestore deletion_policy tracks enable_deletion_protection."""

import collections.abc
import json
import os
from pathlib import Path

import pytest
import tftest

from tests.fixtures import _prepare_root_module

REPO_ROOT = Path(__file__).resolve().parents[3]
MODULE_DIR = REPO_ROOT / "agent-runtime/1-apps"
FIRESTORE_ADDR = (
    "module.firestore.google_firestore_database.firestore_database[0]")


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
    ("enable_deletion_protection", "expected_policy"),
    [
        (True, "ABANDON"),
        (False, "DELETE"),
    ],
)
def test_firestore_deletion_policy(
    initialized_tf: tftest.TerraformTest,
    tmp_path: Path,
    enable_deletion_protection: bool,
    expected_policy: str,
) -> None:
  tfvars_path = tmp_path / f"dp-{enable_deletion_protection}.tfvars.json"
  tfvars = {
      "enable_deletion_protection": enable_deletion_protection,
      "name": "test-agent",
      "networking_config": {
          "subnet": "projects/test-hp-0/regions/europe-west1/subnetworks/sub-0",
          "vpc": "projects/test-hp-0/global/networks/net-0",
      },
      "number": "123456789",
      "prefix": "test",
      "project_id": "test-project",
      "proxy_config": {
          "ip_address": "10.0.0.100",
          "port": 443,
      },
      "region": "europe-west1",
      "service_account_emails": {
          "service-01/iac-rw": "iac-rw@test-project.iam.gserviceaccount.com",
      },
  }
  tfvars_path.write_text(json.dumps(tfvars), encoding="utf-8")

  plan = initialized_tf.plan(output=True, tf_var_file=[tfvars_path])
  policy = plan.resource_changes[FIRESTORE_ADDR]["change"]["after"][
      "deletion_policy"]
  assert policy == expected_policy

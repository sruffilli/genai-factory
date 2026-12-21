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
"""Plan-time tests for outputs_path validation and normalization."""

import collections.abc
import json
import os
from pathlib import Path

import pytest
import tftest

from tests.fixtures import _prepare_root_module

REPO_ROOT = Path(__file__).resolve().parents[3]
MODULE_DIR = REPO_ROOT / "ge-agent-platform/1-apps"
BASE_TFVARS = {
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


@pytest.mark.parametrize("bad_path", ["", "   "])
def test_blank_outputs_path_rejected(
    initialized_tf: tftest.TerraformTest,
    tmp_path: Path,
    bad_path: str,
) -> None:
  tfvars_path = tmp_path / "bad.tfvars.json"
  tfvars_path.write_text(json.dumps({**BASE_TFVARS, "outputs_path": bad_path}))

  with pytest.raises(tftest.TerraformTestError) as exc_info:
    initialized_tf.plan(output=False, tf_var_file=[tfvars_path])

  assert "The outputs_path must be null or a non-empty directory path." in str(
      exc_info.value)


def test_outputs_path_trims_trailing_slash(
    initialized_tf: tftest.TerraformTest,
    tmp_path: Path,
) -> None:
  tfvars_path = tmp_path / "trailing.tfvars.json"
  tfvars_path.write_text(
      json.dumps({
          **BASE_TFVARS,
          "outputs_path": "./outputs/",
      }))

  plan = initialized_tf.plan(output=True, tf_var_file=[tfvars_path])
  change = plan.resource_changes["local_file.tfvars[0]"]["change"]
  assert change["after"]["filename"] == (
      "./outputs/ge-agent-platform-1-apps.auto.tfvars.json")
  assert change["after"]["file_permission"] == "0644"

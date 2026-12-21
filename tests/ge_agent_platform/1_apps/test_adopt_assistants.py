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
"""Plan-time tests for adopt_assistants and import_assistants."""

import collections.abc
import json
import os
import re
from pathlib import Path

import pytest
import tftest

from tests.fixtures import _prepare_root_module

REPO_ROOT = Path(__file__).resolve().parents[3]
MODULE_DIR = REPO_ROOT / "ge-agent-platform/1-apps"


def _base_tfvars(adopt_assistants: bool, import_assistants: bool) -> dict:
  return {
      "adopt_assistants": adopt_assistants,
      "gemini_enterprise_apps": {
          "ge-app-default": {
              "assistant": {
                  "display_name": "Default Assistant",
              },
              "engine": {
                  "display_name": "Default Engine",
              },
          },
          "ge-app-custom": {
              "assistant": {
                  "assistant_id": "custom_assistant",
                  "display_name": "Custom Assistant",
              },
              "collection_id": "custom_collection",
              "engine": {
                  "display_name": "Custom Engine",
              },
              "engine_id": "ge-custom-engine",
          },
          "ge-app-no-assistant": {
              "engine": {
                  "display_name": "No Assistant Engine",
              },
          },
      },
      "import_assistants": import_assistants,
      "location": "eu",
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
def initialized_tf(
    tmp_path_factory: pytest.TempPathFactory,
) -> collections.abc.Iterator[tftest.TerraformTest]:
  """Prepares 1-apps in a temp directory and runs terraform/tofu init once."""
  dummy_creds = tmp_path_factory.mktemp("gcp-creds") / "credentials.json"
  dummy_creds.write_text(
      json.dumps({
          "type": "service_account",
          "project_id": "test-only",
      }))
  with _prepare_root_module(MODULE_DIR) as stage_dir:
    tf = tftest.TerraformTest(
        stage_dir,
        binary=os.environ.get("TERRAFORM", "terraform"),
    )
    # tftest snapshots os.environ once in __init__; mutate tf.env directly so
    # plans stay isolated from ambient host credentials.
    for var_name in (
        "GOOGLE_CREDENTIALS",
        "GOOGLE_CLOUD_KEYFILE_JSON",
        "GCLOUD_KEYFILE_JSON",
        "GOOGLE_OAUTH_ACCESS_TOKEN",
        "GOOGLE_IMPERSONATE_SERVICE_ACCOUNT",
    ):
      tf.env.pop(var_name, None)
    tf.env["GOOGLE_APPLICATION_CREDENTIALS"] = str(dummy_creds)
    tf.setup(upgrade=True)
    try:
      yield tf
    finally:
      del tf


def test_adopt_false_suppresses_import_block(
    initialized_tf: tftest.TerraformTest,
    tmp_path: Path,
) -> None:
  """Pass 1 stays offline even when import_assistants = true in tfvars."""
  tfvars_path = tmp_path / "pass1.tfvars.json"
  tfvars_path.write_text(
      json.dumps(_base_tfvars(adopt_assistants=False, import_assistants=True)))

  plan = initialized_tf.plan(output=True, tf_var_file=[tfvars_path])
  addresses = {r["address"] for r in plan.root_module.get("resources", [])}
  assert "google_discovery_engine_search_engine.default[\"ge-app-default\"]" in addresses
  assert "google_discovery_engine_search_engine.default[\"ge-app-custom\"]" in addresses
  assert not any(
      addr.startswith("google_discovery_engine_assistant.")
      for addr in addresses)
  outputs = plan.get("planned_values", {}).get("outputs", {})
  assert outputs["gemini_enterprise_assistant_names"]["value"] == {}


def test_import_true_targets_expected_assistant_ids(
    initialized_tf: tftest.TerraformTest,
    tmp_path: Path,
) -> None:
  """Declarative import emits the expected Discovery Engine resource IDs."""
  tfvars_path = tmp_path / "pass2.tfvars.json"
  tfvars_path.write_text(
      json.dumps(_base_tfvars(adopt_assistants=True, import_assistants=True)))

  with pytest.raises(tftest.TerraformTestError) as exc_info:
    initialized_tf.plan(output=False, tf_var_file=[tfvars_path])

  err = "\n".join(str(arg) for arg in exc_info.value.args)
  assert "private key" in err
  assert set(re.findall(r'DiscoveryEngineAssistant "([^"]+)"', err)) == {
      ("projects/test-gf-geap-0/locations/eu/collections/default_collection"
       "/engines/ge-app-default/assistants/default_assistant"),
      ("projects/test-gf-geap-0/locations/eu/collections/custom_collection"
       "/engines/ge-custom-engine/assistants/custom_assistant"),
  }

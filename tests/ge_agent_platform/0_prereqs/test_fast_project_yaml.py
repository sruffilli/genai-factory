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
"""Regression tests for FAST-ready 0-prereqs project YAML and Stage 0 wiring."""

import collections.abc
import json
import os
from pathlib import Path

import pytest
import tftest
import yaml

from tests.fixtures import _prepare_root_module

REPO_ROOT = Path(__file__).resolve().parents[3]
FACTORIES = ("ge-agent-platform", "agent-runtime")


@pytest.mark.parametrize("factory", FACTORIES)
def test_project_yamls_are_fast_ready(factory: str) -> None:
  projects_dir = REPO_ROOT / factory / "0-prereqs/data/projects"
  svc_text = (projects_dir / "service-01.yaml").read_text()
  assert "service-01" not in svc_text, (
      f"{factory}: service-01.yaml must use _self_ instead of hardcoded "
      "service-01 references.")

  svc = yaml.safe_load(svc_text)
  for auth_field in ("iam", "iam_by_principals", "iam_bindings"):
    assert auth_field not in svc, (
        f"{factory}: service-01.yaml must use additive IAM so project_reuse "
        f"does not overwrite existing bindings (found {auth_field}).")
  assert svc["shared_vpc_service_config"]["host_project"] == "$project_ids:host"

  host = yaml.safe_load((projects_dir / "host.yaml").read_text())
  for iam_field in ("iam", "iam_by_principals", "iam_by_principals_additive",
                    "iam_bindings", "iam_bindings_additive"):
    assert iam_field not in host, (
        f"{factory}: host.yaml must keep Shared VPC host IAM in "
        f"service-01.yaml shared_vpc_service_config (found {iam_field}).")
  assert host["shared_vpc_host_config"] == {"enabled": True}


@pytest.fixture(scope="module", params=FACTORIES)
def initialized_stage(
    request: pytest.FixtureRequest,
) -> collections.abc.Iterator[tuple[str, tftest.TerraformTest]]:
  """Prepares 0-prereqs in a temp directory and runs terraform/tofu init."""
  factory = request.param
  with _prepare_root_module(REPO_ROOT / factory / "0-prereqs") as stage_dir:
    tf = tftest.TerraformTest(
        stage_dir,
        binary=os.environ.get("TERRAFORM", "terraform"),
    )
    tf.setup(upgrade=True)
    try:
      yield factory, tf
    finally:
      del tf


def test_project_reuse_without_attributes_rejected(
    initialized_stage: tuple[str, tftest.TerraformTest],
    tmp_path: Path,
) -> None:
  factory, tf = initialized_stage
  tfvars_path = tmp_path / f"{factory}-invalid-reuse.tfvars.json"
  tfvars_path.write_text(
      json.dumps({
          "networking_config": {
              "create": False,
              "host_project_id": "host-prj",
          },
          "prefix": "your-prefix",
          "project_config": {
              "project_reuse": {
                  "use_data_source": False,
              },
          },
      }))

  with pytest.raises(tftest.TerraformTestError) as exc_info:
    tf.plan(output=False, tf_var_file=[tfvars_path])

  assert "project_reuse.use_data_source can be false only" in str(
      exc_info.value)


@pytest.mark.parametrize(
    ("identity", "expected_member"),
    [
        ("alice@example.com", "user:alice@example.com"),
        ("ci@my-project.iam.gserviceaccount.com",
         "serviceAccount:ci@my-project.iam.gserviceaccount.com"),
        ("123456789012-compute@developer.gserviceaccount.com",
         "serviceAccount:123456789012-compute@developer.gserviceaccount.com"),
    ],
)
def test_token_creator_member_prefix(
    initialized_stage: tuple[str, tftest.TerraformTest],
    tmp_path: Path,
    identity: str,
    expected_member: str,
) -> None:
  factory, tf = initialized_stage
  override_path = tf.tfdir / "zz_test_override.tf.json"
  tfvars_path = tmp_path / f"{factory}-identity.tfvars.json"
  tfvars_path.write_text(
      json.dumps({
          "networking_config": {
              "create": False,
              "host_project_id": "host-prj",
          },
          "prefix": "your-prefix",
          "project_config": {
              "project_reuse": {
                  "use_data_source": False,
                  "attributes": {
                      "name": f"your-prefix-{factory}",
                      "number": 123456789012,
                  },
              },
          },
      }))
  override_path.write_text(
      json.dumps({"locals": {
          "_effective_user_identity": identity,
      }}))
  try:
    plan = tf.plan(output=True, tf_var_file=[tfvars_path])
  finally:
    override_path.unlink(missing_ok=True)

  resources = {
      r["address"]: r["values"] for r in plan.root_module.get("resources", [])
  }
  member = resources[
      "google_service_account_iam_member.me_sa_token_creator[0]"]["member"]
  assert member == expected_member

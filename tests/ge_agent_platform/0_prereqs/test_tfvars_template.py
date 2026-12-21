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
"""Checks that 0-prereqs propagates enable_deletion_protection to 1-apps."""

from pathlib import Path
import re

REPO_ROOT = Path(__file__).resolve().parents[3]
PREREQS_DIR = REPO_ROOT / "ge-agent-platform/0-prereqs"


def test_tfvars_template_forwards_enable_deletion_protection() -> None:
  tpl = (PREREQS_DIR /
         "templates/terraform.auto.tfvars.tpl").read_text(encoding="utf-8")
  outputs_tf = (PREREQS_DIR / "outputs.tf").read_text(encoding="utf-8")

  assert re.search(
      r"^enable_deletion_protection\s*=\s*\$\{enable_deletion_protection\}\s*$",
      tpl,
      re.MULTILINE,
  ), "terraform.auto.tfvars.tpl must forward enable_deletion_protection"
  assert not re.search(
      r"^enable_deletion_protection\s*=\s*false\b",
      tpl,
      re.MULTILINE,
  ), "terraform.auto.tfvars.tpl must not hardcode deletion protection off"
  assert re.search(
      r"\benable_deletion_protection\s*=\s*var\.enable_deletion_protection\b",
      outputs_tf,
  ), "outputs.tf must pass var.enable_deletion_protection into templatefile"

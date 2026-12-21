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
"""Validation and helper tests for REST provisioner impersonation."""

import collections.abc
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import textwrap

import pytest
import tftest

from tests.fixtures import _prepare_root_module

REPO_ROOT = Path(__file__).resolve().parents[3]
MODULE_DIR = REPO_ROOT / "ge-agent-platform/1-apps"
REST_AUTH_SCRIPT = MODULE_DIR / "scripts/rest-auth.sh"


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


def _write_base_tfvars(path: Path, sa: str | None) -> Path:
  tfvars = {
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
  if sa is not None:
    tfvars["rest_impersonate_service_account"] = sa
  path.write_text(json.dumps(tfvars))
  return path


@pytest.mark.parametrize(
    ("case_id", "sa"),
    [
        ("empty", ""),
        ("whitespace", "   "),
        (
            "leading_space",
            " iac-rw@my-project-id.iam.gserviceaccount.com",
        ),
        (
            "trailing_newline",
            "iac-rw@my-project-id.iam.gserviceaccount.com\n",
        ),
        (
            "embedded_newline",
            "iac-rw@my-project-id.iam.gserviceaccount.com\n--flag",
        ),
        (
            "iam_prefix",
            "serviceAccount:iac-rw@my-project-id.iam.gserviceaccount.com",
        ),
        (
            "shell_semicolon",
            "iac-rw@my-project-id.iam.gserviceaccount.com; id",
        ),
        (
            "command_substitution",
            "$(whoami)@my-project-id.iam.gserviceaccount.com",
        ),
        (
            "leading_hyphen",
            "-iac-rw@my-project-id.iam.gserviceaccount.com",
        ),
        ("non_sa_domain", "user@example.com"),
        ("missing_subdomain", "iac-rw@gserviceaccount.com"),
        ("empty_label", "iac-rw@my..project.iam.gserviceaccount.com"),
        ("uppercase", "IAC-RW@my-project-id.iam.gserviceaccount.com"),
    ],
)
def test_invalid_rest_impersonate_service_account_rejected_at_plan(
    initialized_tf: tftest.TerraformTest,
    tmp_path: Path,
    case_id: str,
    sa: str,
) -> None:
  tfvars_path = _write_base_tfvars(tmp_path / f"{case_id}.tfvars.json", sa)
  with pytest.raises(tftest.TerraformTestError) as exc_info:
    initialized_tf.plan(output=False, tf_var_file=[tfvars_path])
  assert "The rest_impersonate_service_account must be a bare" in str(
      exc_info.value)


@pytest.mark.parametrize(
    ("case_id", "sa"),
    [
        ("compute_default", "1234567890-compute@developer.gserviceaccount.com"),
        ("appspot_default", "my-project-id@appspot.gserviceaccount.com"),
        (
            "domain_scoped",
            "iac-rw@my-project.example.com.iam.gserviceaccount.com",
        ),
    ],
)
def test_valid_rest_impersonate_service_account_accepted_at_plan(
    initialized_tf: tftest.TerraformTest,
    tmp_path: Path,
    case_id: str,
    sa: str,
) -> None:
  tfvars_path = _write_base_tfvars(tmp_path / f"{case_id}.tfvars.json", sa)
  initialized_tf.plan(output=False, tf_var_file=[tfvars_path])


def _extract_local_exec_provisioners() -> list[dict[str, str]]:
  """Extracts all local-exec provisioner blocks from 1-apps/*.tf."""
  resource_re = re.compile(r'^resource\s+"([^"]+)"\s+"([^"]+)"\s*\{', re.M)
  prov_re = re.compile(r'^\s*provisioner\s+"local-exec"\s*\{', re.M)
  heredoc_re = re.compile(r'command\s*=\s*<<-?([A-Za-z_][A-Za-z0-9_]*)\n')
  when_re = re.compile(r'^\s*when\s*=\s*(\w+)', re.M)
  env_re = re.compile(r'^\s*environment\s*=\s*\{', re.M)
  results: list[dict[str, str]] = []

  def _find_block_end(text: str, open_brace_idx: int) -> int:
    depth = 0
    i = open_brace_idx
    n = len(text)
    in_str = False
    while i < n:
      ch = text[i]
      if in_str:
        if ch == "\\" and i + 1 < n:
          i += 2
          continue
        if ch == '"':
          in_str = False
        i += 1
        continue
      if ch == "#":
        nl = text.find("\n", i)
        i = n if nl == -1 else nl + 1
        continue
      if ch == '"':
        in_str = True
        i += 1
        continue
      if ch == "<" and text[i:i + 2] == "<<":
        m = re.match(r"<<-?([A-Za-z_][A-Za-z0-9_]*)\n", text[i:])
        if m:
          marker = m.group(1)
          i += m.end()
          end_m = re.search(rf"^[ \t]*{re.escape(marker)}\s*$", text[i:], re.M)
          i = n if end_m is None else i + end_m.end()
          continue
      if ch == "{":
        depth += 1
      elif ch == "}":
        depth -= 1
        if depth == 0:
          return i
      i += 1
    raise AssertionError("Unbalanced brace in Terraform file")

  for tf_path in sorted(MODULE_DIR.glob("*.tf")):
    text = tf_path.read_text()
    for rm in resource_re.finditer(text):
      r_end = _find_block_end(text, rm.end() - 1)
      r_body = text[rm.end():r_end]
      for pm in prov_re.finditer(r_body):
        p_end = _find_block_end(r_body, pm.end() - 1)
        p_body = r_body[pm.end():p_end]
        wm = when_re.search(p_body)
        when = wm.group(1) if wm else "create"
        em = env_re.search(p_body)
        env_body = ""
        if em:
          e_end = _find_block_end(p_body, em.end() - 1)
          env_body = p_body[em.end():e_end]
        hm = heredoc_re.search(p_body)
        assert hm is not None, f"{rm.group(1)}.{rm.group(2)} missing heredoc"
        marker = hm.group(1)
        rest = p_body[hm.end():]
        end_m = re.search(rf"^[ \t]*{re.escape(marker)}\s*$", rest, re.M)
        assert end_m is not None
        cmd = textwrap.dedent(rest[:end_m.start()])
        results.append({
            "address": f"{rm.group(1)}.{rm.group(2)}",
            "command": cmd,
            "env": env_body,
            "file": tf_path.name,
            "when": when,
        })
  return results


def test_all_local_exec_provisioners_use_rest_auth_helper() -> None:
  """Every local-exec provisioner in 1-apps uses rest-auth.sh and valid bash."""
  provs = _extract_local_exec_provisioners()
  found: list[tuple[str, str]] = []
  for p in provs:
    addr = p["address"]
    env = p["env"]
    cmd = p["command"]
    found.append((addr, p["when"]))
    assert re.search(r"^\s*MODULE_DIR\s*=\s*path\.module\b", env,
                     re.M), (f"{addr} missing MODULE_DIR = path.module")
    assert re.search(r"^\s*REST_IMPERSONATE_SERVICE_ACCOUNT\s*=", env,
                     re.M), (f"{addr} missing REST_IMPERSONATE_SERVICE_ACCOUNT")
    if p["when"] == "destroy":
      assert "self.input.impersonate_service_account" in env, (
          f"{addr} destroy provisioner must read self.input")
    assert 'source "$MODULE_DIR/scripts/rest-auth.sh"' in cmd, (
        f"{addr} does not source rest-auth.sh")
    assert "write_rest_auth_headers" in cmd, (
        f"{addr} does not call write_rest_auth_headers")
    assert "GOOGLE_OAUTH_ACCESS_TOKEN" not in cmd, (
        f"{addr} still duplicates inline token logic")
    unescaped = cmd.replace("$$", "$").replace("%%", "%")
    proc = subprocess.run(
        ["/bin/bash", "-n"],
        input=unescaped,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"{addr} bash -n failed: {proc.stderr}"

  assert len(found) == 7
  assert sorted(found) == [
      ("terraform_data.app_agent_gateway_patch", "create"),
      ("terraform_data.app_data_stores", "create"),
      ("terraform_data.companion_data_store_detach", "destroy"),
      ("terraform_data.data_connector_detach", "destroy"),
      ("terraform_data.data_store_detach", "destroy"),
      ("terraform_data.mcp_agent_gateway_patch", "create"),
      ("terraform_data.mcp_data_connector_detach", "destroy"),
  ]


def _make_fake_gcloud(bin_dir: Path, log_file: Path, mode: str) -> None:
  script = bin_dir / "gcloud"
  script.write_text(f"""#!/bin/bash
set -euo pipefail
printf '%s\\n' "$*" >> {json.dumps(str(log_file))}
args="$*"
mode={json.dumps(mode)}
case "$mode" in
  ok)
    if [[ "$args" == *"--impersonate-service-account="* ]]; then
      sa="${{args#*--impersonate-service-account=}}"
      sa="${{sa%% *}}"
      printf 'tok-user-%s\\n' "$sa"
    else
      printf 'tok-user-ambient\\n'
    fi
    ;;
  adc_only)
    if [[ "$args" == "auth application-default print-access-token"* ]]; then
      if [[ "$args" == *"--impersonate-service-account="* ]]; then
        sa="${{args#*--impersonate-service-account=}}"
        sa="${{sa%% *}}"
        printf 'tok-adc-%s\\n' "$sa"
      else
        printf 'tok-adc-ambient\\n'
      fi
    else
      echo "ERROR: no active account" >&2
      exit 1
    fi
    ;;
  fail_all)
    echo "ERROR: PERMISSION_DENIED" >&2
    exit 1
    ;;
  fail_with_stdout)
    printf 'tok-partial-output\\n'
    echo "ERROR: PERMISSION_DENIED" >&2
    exit 1
    ;;
  empty)
    printf ''
    ;;
esac
""")
  script.chmod(0o755)


def _run_helper(
    tmp_path: Path,
    extra_env: dict[str, str],
    fallback_project: str = "proj-fallback",
    gcloud_mode: str = "ok",
    bash_opts: str = "set -euo pipefail",
) -> tuple[subprocess.CompletedProcess[str], Path, list[str]]:
  bin_dir = tmp_path / "bin"
  bin_dir.mkdir(exist_ok=True)
  log_file = tmp_path / "gcloud.log"
  if log_file.exists():
    log_file.unlink()
  _make_fake_gcloud(bin_dir, log_file, gcloud_mode)
  hdr_file = tmp_path / "hdr.cfg"
  hdr_file.write_text("")
  hdr_file.chmod(0o644)

  env = {
      "PATH": f"{bin_dir}:/usr/bin:/bin",
      **extra_env,
  }
  proc = subprocess.run(
      [
          "/bin/bash",
          "-c",
          f'{bash_opts}; source "{REST_AUTH_SCRIPT}"; '
          f'write_rest_auth_headers "{hdr_file}" "{fallback_project}"',
      ],
      env=env,
      capture_output=True,
      text=True,
      check=False,
  )
  calls = log_file.read_text().splitlines() if log_file.exists() else []
  return proc, hdr_file, calls


def test_rest_auth_script_syntax() -> None:
  proc = subprocess.run(
      ["/bin/bash", "-n", str(REST_AUTH_SCRIPT)],
      capture_output=True,
      text=True,
      check=False,
  )
  assert proc.returncode == 0, proc.stderr


def test_rest_auth_precedence_and_quota(tmp_path: Path) -> None:
  var_sa = "var-sa@my-project-id.iam.gserviceaccount.com"
  tf_sa = "tf-sa@my-project-id.iam.gserviceaccount.com"
  gc_sa = "gc-sa@my-project-id.iam.gserviceaccount.com"

  # 1. GOOGLE_OAUTH_ACCESS_TOKEN beats everything and does not call gcloud.
  proc, hdr, calls = _run_helper(
      tmp_path,
      {
          "GOOGLE_OAUTH_ACCESS_TOKEN": "tok-pre-minted-example",
          "REST_IMPERSONATE_SERVICE_ACCOUNT": var_sa,
          "GOOGLE_IMPERSONATE_SERVICE_ACCOUNT": tf_sa,
          "CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT": gc_sa,
          "GOOGLE_BILLING_PROJECT": "proj-billing",
          "CLOUDSDK_BILLING_QUOTA_PROJECT": "proj-quota",
      },
  )
  assert proc.returncode == 0, proc.stderr
  assert calls == []
  assert "tok-pre-minted-example" not in proc.stdout
  assert "tok-pre-minted-example" not in proc.stderr
  assert stat.S_IMODE(hdr.stat().st_mode) == 0o600
  assert hdr.read_text() == (
      'header = "Authorization: Bearer tok-pre-minted-example"\n'
      'header = "X-Goog-User-Project: proj-billing"\n')

  # 2. REST_IMPERSONATE_SERVICE_ACCOUNT beats GOOGLE_ and CLOUDSDK_ env vars.
  proc, hdr, calls = _run_helper(
      tmp_path,
      {
          "REST_IMPERSONATE_SERVICE_ACCOUNT": var_sa,
          "GOOGLE_IMPERSONATE_SERVICE_ACCOUNT": tf_sa,
          "CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT": gc_sa,
          "CLOUDSDK_BILLING_QUOTA_PROJECT": "proj-quota",
      },
  )
  assert proc.returncode == 0, proc.stderr
  assert calls == [
      f"auth print-access-token --impersonate-service-account={var_sa}"
  ]
  assert f"tok-user-{var_sa}" not in proc.stdout
  assert f"tok-user-{var_sa}" not in proc.stderr
  assert hdr.read_text() == (
      f'header = "Authorization: Bearer tok-user-{var_sa}"\n'
      'header = "X-Goog-User-Project: proj-quota"\n')

  # 3. GOOGLE_IMPERSONATE_SERVICE_ACCOUNT beats CLOUDSDK_ when var is empty.
  proc, hdr, calls = _run_helper(
      tmp_path,
      {
          "REST_IMPERSONATE_SERVICE_ACCOUNT": "",
          "GOOGLE_IMPERSONATE_SERVICE_ACCOUNT": tf_sa,
          "CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT": gc_sa,
      },
  )
  assert proc.returncode == 0, proc.stderr
  assert calls == [
      f"auth print-access-token --impersonate-service-account={tf_sa}"
  ]
  assert hdr.read_text() == (
      f'header = "Authorization: Bearer tok-user-{tf_sa}"\n'
      'header = "X-Goog-User-Project: proj-fallback"\n')

  # 4. CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT honored when others unset.
  proc, hdr, calls = _run_helper(
      tmp_path,
      {
          "CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT": gc_sa,
      },
  )
  assert proc.returncode == 0, proc.stderr
  assert calls == [
      f"auth print-access-token --impersonate-service-account={gc_sa}"
  ]
  assert hdr.read_text() == (
      f'header = "Authorization: Bearer tok-user-{gc_sa}"\n'
      'header = "X-Goog-User-Project: proj-fallback"\n')

  # 5. Ambient fallback when all unset.
  proc, hdr, calls = _run_helper(tmp_path, {})
  assert proc.returncode == 0, proc.stderr
  assert calls == ["auth print-access-token"]
  assert hdr.read_text() == (
      'header = "Authorization: Bearer tok-user-ambient"\n'
      'header = "X-Goog-User-Project: proj-fallback"\n')


def test_rest_auth_adc_fallback_and_fail_closed(tmp_path: Path) -> None:
  sa = "iac-rw@my-project-id.iam.gserviceaccount.com"

  # Impersonated ADC fallback keeps --impersonate-service-account.
  proc, hdr, calls = _run_helper(
      tmp_path,
      {"REST_IMPERSONATE_SERVICE_ACCOUNT": sa},
      gcloud_mode="adc_only",
  )
  assert proc.returncode == 0, proc.stderr
  assert calls == [
      f"auth print-access-token --impersonate-service-account={sa}",
      f"auth application-default print-access-token --impersonate-service-account={sa}",
  ]
  assert f"Bearer tok-adc-{sa}" in hdr.read_text()

  # Ambient ADC fallback works when no impersonation is configured.
  proc, hdr, calls = _run_helper(tmp_path, {}, gcloud_mode="adc_only")
  assert proc.returncode == 0, proc.stderr
  assert calls == [
      "auth print-access-token",
      "auth application-default print-access-token",
  ]
  assert "Bearer tok-adc-ambient" in hdr.read_text()

  # Fail closed when both impersonated gcloud calls fail (never calls ambient).
  proc, hdr, calls = _run_helper(
      tmp_path,
      {"REST_IMPERSONATE_SERVICE_ACCOUNT": sa},
      gcloud_mode="fail_all",
  )
  assert proc.returncode != 0
  assert all(f"--impersonate-service-account={sa}" in c for c in calls)
  assert len(calls) == 2

  # Empty token fails closed.
  proc, _, _ = _run_helper(tmp_path, {}, gcloud_mode="empty")
  assert proc.returncode != 0

  # Invalid SA supplied via env var fails closed without invoking gcloud.
  proc, hdr, calls = _run_helper(
      tmp_path,
      {"GOOGLE_IMPERSONATE_SERVICE_ACCOUNT": f"serviceAccount:{sa}"},
  )
  assert proc.returncode != 0
  assert calls == []
  assert hdr.read_text() == ""

  # Callers without set -e reject partial stdout from failing gcloud calls.
  for env in ({"REST_IMPERSONATE_SERVICE_ACCOUNT": sa}, {}):
    proc, hdr, _ = _run_helper(
        tmp_path,
        env,
        gcloud_mode="fail_with_stdout",
        bash_opts="set +e",
    )
    assert proc.returncode != 0
    assert hdr.read_text() == ""
    assert "tok-partial-output" not in proc.stdout
    assert "tok-partial-output" not in proc.stderr


@pytest.mark.parametrize(
    ("case_id", "bad_token"),
    [
        ("whitespace_only", "   "),
        ("tab_only", "\t"),
        ("double_quote", 'tok"injected'),
        ("backslash", "tok\\injected"),
        ("newline", "tok\nheader = X-Injected: 1"),
        ("carriage_return", "tok\rinjected"),
        ("control_char", "tok\x01injected"),
        ("inner_space", "tok injected"),
    ],
)
def test_rest_auth_rejects_invalid_tokens(
    tmp_path: Path,
    case_id: str,
    bad_token: str,
) -> None:
  del case_id
  proc, hdr, calls = _run_helper(
      tmp_path,
      {"GOOGLE_OAUTH_ACCESS_TOKEN": bad_token},
  )
  assert proc.returncode != 0
  assert calls == []
  assert hdr.read_text() == ""
  assert bad_token not in proc.stdout
  assert bad_token not in proc.stderr
  assert "injected" not in proc.stdout
  assert "injected" not in proc.stderr
  assert "X-Injected" not in proc.stdout
  assert "X-Injected" not in proc.stderr


@pytest.mark.parametrize(
    "env_var",
    ["GOOGLE_BILLING_PROJECT", "CLOUDSDK_BILLING_QUOTA_PROJECT"],
)
@pytest.mark.parametrize(
    ("case_id", "bad_project"),
    [
        ("whitespace_only", "   "),
        ("double_quote", 'proj"injected'),
        ("backslash", "proj\\injected"),
        ("newline", "proj\nheader = X-Injected: 1"),
        ("carriage_return", "proj\rinjected"),
        ("uppercase", "PROJ-UPPER"),
        ("leading_dash", "-proj-bad"),
        ("space", "proj bad"),
    ],
)
def test_rest_auth_rejects_invalid_quota_projects(
    tmp_path: Path,
    env_var: str,
    case_id: str,
    bad_project: str,
) -> None:
  del case_id
  proc, hdr, _ = _run_helper(
      tmp_path,
      {
          "GOOGLE_OAUTH_ACCESS_TOKEN": "tok-pre-minted-example",
          env_var: bad_project,
      },
  )
  assert proc.returncode != 0
  assert hdr.read_text() == ""


def test_rest_auth_accepts_domain_scoped_quota_project(tmp_path: Path) -> None:
  proc, hdr, _ = _run_helper(
      tmp_path,
      {
          "GOOGLE_OAUTH_ACCESS_TOKEN": "tok-pre-minted-example",
          "GOOGLE_BILLING_PROJECT": "example.com:my-proj-1",
      },
  )
  assert proc.returncode == 0, proc.stderr
  assert hdr.read_text() == (
      'header = "Authorization: Bearer tok-pre-minted-example"\n'
      'header = "X-Goog-User-Project: example.com:my-proj-1"\n')


@pytest.mark.parametrize(
    "env_var",
    [
        "REST_IMPERSONATE_SERVICE_ACCOUNT",
        "GOOGLE_IMPERSONATE_SERVICE_ACCOUNT",
        "CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT",
    ],
)
@pytest.mark.parametrize(
    ("case_id", "bad_sa"),
    [
        ("whitespace_only", "   "),
        ("trailing_newline", "iac-rw@my-project-id.iam.gserviceaccount.com\n"),
        (
            "embedded_newline",
            "iac-rw@my-project-id.iam.gserviceaccount.com\n--flag",
        ),
        ("uppercase", "IAC-RW@my-project-id.iam.gserviceaccount.com"),
    ],
)
def test_rest_auth_rejects_invalid_impersonate_env(
    tmp_path: Path,
    env_var: str,
    case_id: str,
    bad_sa: str,
) -> None:
  del case_id
  proc, hdr, calls = _run_helper(tmp_path, {env_var: bad_sa})
  assert proc.returncode != 0
  assert calls == []
  assert hdr.read_text() == ""

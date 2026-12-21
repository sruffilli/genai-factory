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
"""Tests for search_engine destroy ordering and destroy-time detach hooks."""

import collections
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
EXPECTED_DESTROY_RESOURCES = {
    "google_discovery_engine_data_store.companion",
    "google_discovery_engine_data_store.default",
    "google_discovery_engine_data_connector.default",
    "google_discovery_engine_data_connector.mcp",
}


def _extract_destroy_scripts() -> dict[str, str]:
  """Extracts and unescapes all when = destroy local-exec scripts in 1-apps."""
  scripts: dict[str, str] = {}
  for tf_path in sorted(MODULE_DIR.glob("*.tf")):
    lines = tf_path.read_text().splitlines()
    for idx, line in enumerate(lines):
      if not re.match(r"^\s*when\s*=\s*destroy\b", line):
        continue
      resource_addr = None
      for back in range(idx - 1, -1, -1):
        match = re.match(r'^resource\s+"([^"]+)"\s+"([^"]+)"', lines[back])
        if match:
          resource_addr = f"{match.group(1)}.{match.group(2)}"
          break
      assert resource_addr is not None, f"No resource found above {tf_path}:{idx + 1}"
      heredoc_start = idx
      while heredoc_start < len(lines) and "<<-EOT" not in lines[heredoc_start]:
        heredoc_start += 1
      heredoc_end = heredoc_start + 1
      while heredoc_end < len(lines) and lines[heredoc_end].strip() != "EOT":
        heredoc_end += 1
      raw = "\n".join(lines[heredoc_start + 1:heredoc_end])
      assert resource_addr not in scripts, (
          f"Duplicate when = destroy provisioner on {resource_addr}")
      assert not re.search(r"(?:^|[^$])(?:\$\$)*\$\{", raw), (
          f"Unescaped Terraform interpolation in {resource_addr} destroy hook")
      assert not re.search(r"(?:^|[^%])(?:%%)*%\{", raw), (
          f"Unescaped Terraform template directive in {resource_addr} destroy hook"
      )
      rendered = textwrap.dedent(raw).replace("$${", "${").replace("%%{", "%{")
      scripts[resource_addr] = rendered + "\n"
  return scripts


def _normalize_dot_node(label: str) -> str:
  """Normalizes Terraform and OpenTofu DOT node labels to resource addresses."""
  unescaped = re.sub(r"\\(.)", r"\1", label)
  stripped = unescaped.removeprefix("[root] ")
  # Keep (close) distinct from the base node so provider[...] (close) never
  # merges with provider[...] and creates false transitive paths.
  return stripped.removesuffix(" (expand)")


def _parse_dot_edges(graph: str) -> set[tuple[str, str]]:
  """Parses DOT directed edges into normalized (source, target) pairs."""
  edges: set[tuple[str, str]] = set()
  for src, dst in re.findall(r'"((?:\\.|[^"\\])+)"\s*->\s*"((?:\\.|[^"\\])+)"',
                             graph):
    edges.add((_normalize_dot_node(src), _normalize_dot_node(dst)))
  return edges


def _reachable(edges: set[tuple[str, str]], start: str) -> set[str]:
  """Returns all nodes reachable from start via directed edges."""
  adjacency: dict[str, set[str]] = collections.defaultdict(set)
  for src, dst in edges:
    adjacency[src].add(dst)
  visited: set[str] = set()
  queue = collections.deque(adjacency.get(start, set()))
  while queue:
    node = queue.popleft()
    if node in visited:
      continue
    visited.add(node)
    queue.extend(adjacency.get(node, set()) - visited)
  return visited


def _write_executable(path: Path, content: str) -> None:
  path.write_text(content)
  path.chmod(path.stat().st_mode | stat.S_IXUSR)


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


@pytest.fixture(scope="module")
def destroy_script() -> str:
  scripts = _extract_destroy_scripts()
  assert set(scripts.keys()) == EXPECTED_DESTROY_RESOURCES
  unique_bodies = set(scripts.values())
  assert len(unique_bodies) == 1
  return next(iter(unique_bodies))


def test_search_engine_depends_on_data_stores_only(
    initialized_tf: tftest.TerraformTest,) -> None:
  binary = os.environ.get("TERRAFORM", "terraform")
  validate = subprocess.run(
      [binary, "validate"],
      cwd=initialized_tf.tfdir,
      capture_output=True,
      text=True,
      check=False,
  )
  assert validate.returncode == 0, validate.stdout + validate.stderr

  engine = "google_discovery_engine_search_engine.default"
  companion = "google_discovery_engine_data_store.companion"
  default = "google_discovery_engine_data_store.default"
  for graph_cmd in ([binary, "graph"], [binary, "graph", "-type=plan"]):
    graph = subprocess.run(
        graph_cmd,
        cwd=initialized_tf.tfdir,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    edges = _parse_dot_edges(graph)
    assert (engine, companion) in edges, f"Missing edge in {graph_cmd}"
    assert (engine, default) in edges, f"Missing edge in {graph_cmd}"
    # Keep connectors decoupled for targeted destroy (-target).
    reachable = _reachable(edges, engine)
    assert "google_discovery_engine_data_connector.default" not in reachable, (
        f"Unexpected connector reachability in {graph_cmd}")
    assert "google_discovery_engine_data_connector.mcp" not in reachable, (
        f"Unexpected MCP connector reachability in {graph_cmd}")


def test_parse_dot_edges_handles_terraform_and_opentofu_formats() -> None:
  sample = textwrap.dedent("""\
      digraph {
        "a" -> "b";
        "module.x[\\"k\\"]" -> "google_foo.bar";
        "[root] eng (expand)" -> "[root] ds (expand)"
        "[root] eng (expand)" -> "[root] provider[\\"registry.opentofu.org/hashicorp/google\\"]"
        "[root] conn (expand)" -> "[root] provider[\\"registry.opentofu.org/hashicorp/google\\"]"
        "[root] provider[\\"registry.opentofu.org/hashicorp/google\\"] (close)" -> "[root] eng (expand)"
        "[root] provider[\\"registry.opentofu.org/hashicorp/google\\"] (close)" -> "[root] conn (expand)"
      }
  """)
  edges = _parse_dot_edges(sample)
  provider = 'provider["registry.opentofu.org/hashicorp/google"]'
  assert ("a", "b") in edges
  assert ('module.x["k"]', "google_foo.bar") in edges
  assert ("eng", "ds") in edges
  assert (f"{provider} (close)", "conn") in edges
  assert "conn" not in _reachable(edges, "eng")


def test_all_destroy_scripts_pass_bash_syntax_check() -> None:
  scripts = _extract_destroy_scripts()
  assert set(scripts.keys()) == EXPECTED_DESTROY_RESOURCES
  for resource_addr, body in scripts.items():
    result = subprocess.run(
        ["/bin/bash", "-n"],
        input=body,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"{resource_addr}: {result.stderr}"


def _run_destroy_hook(
    tmp_path: Path,
    script: str,
    gcloud_body: str,
    curl_body: str,
    extra_env: dict[str, str],
) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
  bin_dir = tmp_path / "bin"
  bin_dir.mkdir(exist_ok=True)
  gcloud_log = tmp_path / "gcloud.log"
  curl_log = tmp_path / "curl.log"
  gcloud_log.write_text("")
  curl_log.write_text("")
  _write_executable(
      bin_dir / "gcloud",
      f"#!/bin/bash\nprintf '%s\\n' \"$*\" >> {json.dumps(str(gcloud_log))}\n{gcloud_body}\n",
  )
  _write_executable(
      bin_dir / "curl",
      f"#!/bin/bash\nprintf '%s\\n' \"$*\" >> {json.dumps(str(curl_log))}\n{curl_body}\n",
  )
  env = {
      "PATH": f"{bin_dir}:{os.environ['PATH']}",
      "DATA_STORE_IDS": '["app-companion"]',
      "DELETION_POLICY": "DELETE",
      "LOCATION": "eu",
      "PROJECT": f"test-proj-{tmp_path.name}",
      "TMPDIR": str(tmp_path),
  }
  env.update(extra_env)
  proc = subprocess.run(
      ["/bin/bash", "-c", script],
      env=env,
      capture_output=True,
      text=True,
      check=False,
  )
  return proc, gcloud_log, curl_log


_NO_ENGINES_CURL = """
out=""
hdr=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -o) out="$2"; shift 2 ;;
    -K) hdr="$2"; shift 2 ;;
    *) shift ;;
  esac
done
if [[ -n "$hdr" && -n "${HDR_DUMP:-}" ]]; then
  cat "$hdr" > "$HDR_DUMP"
fi
printf '{}' > "$out"
printf '200'
"""


def test_deletion_policy_prevent_exits_without_auth(
    tmp_path: Path, destroy_script: str) -> None:
  proc, gcloud_log, curl_log = _run_destroy_hook(
      tmp_path,
      destroy_script,
      "exit 99",
      "exit 99",
      {"DELETION_POLICY": "PREVENT"},
  )
  assert proc.returncode == 0, proc.stderr
  assert gcloud_log.read_text() == ""
  assert curl_log.read_text() == ""


def test_oauth_token_and_quota_project_skip_gcloud(tmp_path: Path,
                                                   destroy_script: str) -> None:
  hdr_dump = tmp_path / "hdr.txt"
  proc, gcloud_log, curl_log = _run_destroy_hook(
      tmp_path,
      destroy_script,
      "exit 99",
      _NO_ENGINES_CURL,
      {
          "GOOGLE_OAUTH_ACCESS_TOKEN": "tok-123",
          "CLOUDSDK_BILLING_QUOTA_PROJECT": "quota-proj",
          "HDR_DUMP": str(hdr_dump),
      },
  )
  assert proc.returncode == 0, proc.stderr
  assert gcloud_log.read_text() == ""
  assert "Bearer tok-123" in hdr_dump.read_text()
  assert "X-Goog-User-Project: quota-proj" in hdr_dump.read_text()
  assert curl_log.read_text().strip() != ""


def test_whitespace_oauth_token_fails_without_fallback(
    tmp_path: Path, destroy_script: str) -> None:
  proc, gcloud_log, curl_log = _run_destroy_hook(
      tmp_path,
      destroy_script,
      "echo should-not-run",
      _NO_ENGINES_CURL,
      {"GOOGLE_OAUTH_ACCESS_TOKEN": "   "},
  )
  assert proc.returncode != 0
  assert "Failed to obtain an access token" in proc.stderr
  assert gcloud_log.read_text() == ""
  assert curl_log.read_text() == ""


@pytest.mark.parametrize(
    ("env_vars", "expected_sa"),
    [
        (
            {
                "GOOGLE_IMPERSONATE_SERVICE_ACCOUNT":
                    "g@example.iam.gserviceaccount.com",
                "CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT":
                    "c@example.iam.gserviceaccount.com",
            },
            "g@example.iam.gserviceaccount.com",
        ),
        (
            {
                "CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT":
                    "c@example.iam.gserviceaccount.com",
            },
            "c@example.iam.gserviceaccount.com",
        ),
    ],
)
def test_impersonation_env_vars_never_fall_back_on_failure(
    tmp_path: Path,
    destroy_script: str,
    env_vars: dict[str, str],
    expected_sa: str,
) -> None:
  proc, gcloud_log, curl_log = _run_destroy_hook(
      tmp_path,
      destroy_script,
      'if [[ "$*" == *"application-default"* ]]; then echo leaked-adc; exit 0; fi\necho "denied" >&2; exit 1',
      _NO_ENGINES_CURL,
      env_vars,
  )
  assert proc.returncode != 0
  assert "denied" in proc.stderr
  calls = gcloud_log.read_text().strip().splitlines()
  assert calls == [
      f"auth print-access-token --impersonate-service-account={expected_sa}"
  ]
  assert curl_log.read_text() == ""


@pytest.mark.parametrize(
    ("env_vars", "expected_sa"),
    [
        (
            {
                "GOOGLE_IMPERSONATE_SERVICE_ACCOUNT":
                    "g@example.iam.gserviceaccount.com",
            },
            "g@example.iam.gserviceaccount.com",
        ),
        (
            {
                "GOOGLE_IMPERSONATE_SERVICE_ACCOUNT":
                    "",
                "CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT":
                    "c@example.iam.gserviceaccount.com",
            },
            "c@example.iam.gserviceaccount.com",
        ),
    ],
)
def test_impersonation_env_vars_succeed_with_single_gcloud_call(
    tmp_path: Path,
    destroy_script: str,
    env_vars: dict[str, str],
    expected_sa: str,
) -> None:
  hdr_dump = tmp_path / "hdr.txt"
  proc, gcloud_log, _ = _run_destroy_hook(
      tmp_path,
      destroy_script,
      'echo "imp-token"',
      _NO_ENGINES_CURL,
      {
          **env_vars, "HDR_DUMP": str(hdr_dump)
      },
  )
  assert proc.returncode == 0, proc.stderr
  assert "ambient gcloud credentials" not in proc.stderr
  assert "Authorization: Bearer imp-token" in hdr_dump.read_text()
  calls = gcloud_log.read_text().strip().splitlines()
  assert calls == [
      f"auth print-access-token --impersonate-service-account={expected_sa}"
  ]


def test_ambient_fallback_warns_and_uses_adc_when_gcloud_fails(
    tmp_path: Path, destroy_script: str) -> None:
  hdr_dump = tmp_path / "hdr.txt"
  gcloud_stub = """
if [[ "$*" == *"application-default"* ]]; then
  echo "adc-token"
  exit 0
fi
echo "no active account" >&2
exit 1
"""
  proc, gcloud_log, _ = _run_destroy_hook(
      tmp_path,
      destroy_script,
      gcloud_stub,
      _NO_ENGINES_CURL,
      {"HDR_DUMP": str(hdr_dump)},
  )
  assert proc.returncode == 0, proc.stderr
  assert "ambient gcloud credentials" in proc.stderr
  assert "no active account" in proc.stderr
  assert "application-default credentials" in proc.stderr
  assert "Bearer adc-token" in hdr_dump.read_text()
  assert len(gcloud_log.read_text().strip().splitlines()) == 2


def test_empty_gcloud_tokens_fail_closed(tmp_path: Path,
                                         destroy_script: str) -> None:
  proc, _, curl_log = _run_destroy_hook(
      tmp_path,
      destroy_script,
      "printf '   \\n'",
      _NO_ENGINES_CURL,
      {},
  )
  assert proc.returncode != 0
  assert "Failed to obtain an access token" in proc.stderr
  assert curl_log.read_text() == ""


@pytest.mark.parametrize(
    ("existing_stores", "targets", "expected_payload"),
    [
        (["ds-1", "app-companion"], ["app-companion"], {
            "dataStoreIds": []
        }),
        (["ds-1", "ds-2", "ds-3"], ["ds-2"], {
            "dataStoreIds": ["ds-1", "ds-3"]
        }),
    ],
)
def test_detach_patches_expected_data_store_ids(
    tmp_path: Path,
    destroy_script: str,
    existing_stores: list[str],
    targets: list[str],
    expected_payload: dict[str, list[str]],
) -> None:
  payload_file = tmp_path / "patch.json"
  engines_body = json.dumps({
      "engines": [{
          "name":
              "projects/p/locations/eu/collections/default_collection/engines/e1",
          "dataStoreIds":
              existing_stores,
      }]
  })
  curl_stub = f"""
method="GET"
out=""
url=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -X) method="$2"; shift 2 ;;
    -o) out="$2"; shift 2 ;;
    -K|-H|-w|--data-binary) shift 2 ;;
    *) url="$1"; shift ;;
  esac
done
if [[ "$method" == "PATCH" ]]; then
  cat > {json.dumps(str(payload_file))}
  printf '{{}}' > "$out"
  printf '200'
elif [[ "$url" == *"/collections" ]]; then
  printf '{{}}' > "$out"
  printf '200'
else
  printf '%s' {json.dumps(engines_body)} > "$out"
  printf '200'
fi
"""
  proc, _, _ = _run_destroy_hook(
      tmp_path,
      destroy_script,
      "exit 99",
      curl_stub,
      {
          "GOOGLE_OAUTH_ACCESS_TOKEN": "tok-123",
          "DATA_STORE_IDS": json.dumps(targets),
      },
  )
  assert proc.returncode == 0, proc.stderr
  assert json.loads(payload_file.read_text()) == expected_payload


def test_detach_patch_http_403_fails_closed(tmp_path: Path,
                                            destroy_script: str) -> None:
  engines_body = json.dumps({
      "engines": [{
          "name":
              "projects/p/locations/eu/collections/default_collection/engines/e1",
          "dataStoreIds": ["ds-1", "app-companion"],
      }]
  })
  curl_stub = f"""
method="GET"
out=""
url=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -X) method="$2"; shift 2 ;;
    -o) out="$2"; shift 2 ;;
    -K|-H|-w|--data-binary) shift 2 ;;
    *) url="$1"; shift ;;
  esac
done
if [[ "$method" == "PATCH" ]]; then
  cat >/dev/null
  printf '{{"error":{{"code":403}}}}' > "$out"
  printf '403'
elif [[ "$url" == *"/collections" ]]; then
  printf '{{}}' > "$out"
  printf '200'
else
  printf '%s' {json.dumps(engines_body)} > "$out"
  printf '200'
fi
"""
  proc, _, _ = _run_destroy_hook(
      tmp_path,
      destroy_script,
      "exit 99",
      curl_stub,
      {"GOOGLE_OAUTH_ACCESS_TOKEN": "tok-123"},
  )
  assert proc.returncode != 0
  assert "Failed to detach stores" in proc.stderr
  assert "HTTP 403" in proc.stderr


def test_google_billing_project_overrides_cloudsdk_quota_project(
    tmp_path: Path, destroy_script: str) -> None:
  hdr_dump = tmp_path / "hdr.txt"
  proc, _, _ = _run_destroy_hook(
      tmp_path,
      destroy_script,
      "exit 99",
      _NO_ENGINES_CURL,
      {
          "GOOGLE_OAUTH_ACCESS_TOKEN": "tok-123",
          "GOOGLE_BILLING_PROJECT": "billing-proj",
          "CLOUDSDK_BILLING_QUOTA_PROJECT": "quota-proj",
          "HDR_DUMP": str(hdr_dump),
      },
  )
  assert proc.returncode == 0, proc.stderr
  assert "X-Goog-User-Project: billing-proj" in hdr_dump.read_text()

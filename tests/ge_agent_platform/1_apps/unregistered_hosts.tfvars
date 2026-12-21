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

name = "agw-geap"

project_id = "my-project-id"
number     = "123456789012"

region = "europe-west1"

networking_config = {
  subnet = "projects/my-project-id/regions/europe-west1/subnetworks/sub-0"
  vpc    = "projects/my-project-id/global/networks/net-0"
}

agent_registry_services = {
  registered-api = {
    display_name = "Registered API"
    url          = "https://api.example.com"
    access_policy_rules = {
      allow-agent = {
        description = "Verify service-level rule merges cleanly with unregistered_hosts"
        principals = [
          "principal://agents.global.org-123456789012.system.id.goog/resources/aiplatform/projects/123456789012/locations/europe-west1/reasoningEngines/agent-0"
        ]
      }
    }
  }
}

access_policies = {
  agw-geap = {
    display_name = "GEAP Unregistered Hosts Policy"
    rules = {
      single-host-with-or = {
        description = "Single unregistered host paired with OR condition"
        principals = [
          "principal://agents.global.org-123456789012.system.id.goog/resources/aiplatform/projects/123456789012/locations/europe-west1/reasoningEngines/agent-0"
        ]
        unregistered_hosts = ["ocr.example.com"]
        condition          = "destination.unregistered.method == 'GET' || destination.unregistered.method == 'POST'"
      }
      single-host-dedup = {
        description        = "Single unregistered host deduplicated across case"
        principals         = ["principal://goog/subject/user@example.com"]
        unregistered_hosts = ["OCR.Example.COM", "ocr.example.com"]
      }
      multi-host-normalized = {
        description = "Multiple unregistered hosts normalized for case and duplicates"
        principals = [
          "principal://agents.global.org-123456789012.system.id.goog/resources/aiplatform/projects/123456789012/locations/europe-west1/reasoningEngines/agent-0"
        ]
        unregistered_hosts = [
          "IAMCredentials.mtls.googleapis.com",
          "firestore.mtls.googleapis.com",
          "iamcredentials.mtls.googleapis.com",
          "TELEMETRY.MTLS.GOOGLEAPIS.COM",
        ]
      }
      null-hosts-raw-or = {
        description        = "Null unregistered_hosts preserves raw OR condition"
        principals         = ["principal://goog/subject/user@example.com"]
        unregistered_hosts = null
        condition          = "destination.unregistered.host.endsWith('.example.com') || destination.unregistered.host == 'partner.example.org'"
      }
    }
  }
}

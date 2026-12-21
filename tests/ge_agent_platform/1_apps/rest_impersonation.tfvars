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

project_id = "test-gf-geap-0"
number     = "1234567890"

region   = "europe-west1"
location = "eu"

rest_impersonate_service_account = "iac-rw@my-project-id.iam.gserviceaccount.com"

networking_config = {
  subnet = "projects/test-gf-geap-hp-0/regions/europe-west1/subnetworks/sub-0"
  vpc    = "projects/test-gf-geap-hp-0/global/networks/net-0"
}

gemini_enterprise_data_stores = {
  kb-docs = {
    app_ids        = ["ge-app-single"]
    content_config = "NO_CONTENT"
    display_name   = "Knowledge Base Docs"
  }
}

gemini_enterprise_apps = {
  ge-app-main = {
    engine = {
      display_name = "Gemini Enterprise Main"
    }
  }
  ge-app-single = {
    egress_agent_gateway = ""
    engine = {
      display_name = "Single Store App"
    }
  }
}

gemini_enterprise_data_connectors = {
  confluence = {
    data_source             = "confluence"
    app_ids                 = ["ge-app-main"]
    collection_display_name = "Confluence Cloud"
    connector_modes         = ["DATA_INGESTION"]
    entities = [
      { entity_name = "page" },
    ]
    params = {
      api_token    = "projects/test-gf-geap-0/secrets/confluence-token/versions/1"
      auth_type    = "BASIC_AUTH"
      instance_uri = "https://example.atlassian.net"
      user_account = "admin@example.com"
    }
    refresh_interval = "86400s"
    sync_mode        = "PERIODIC"
  }
}

agent_registry_services = {
  weather-mcp = {
    display_name          = "Weather MCP Server"
    url                   = "https://weather-mcp.example.com/mcp"
    type                  = "mcp_server"
    protocol              = "JSONRPC"
    content               = "{}"
    agent_gateway_app_ids = ["ge-app-main"]
  }
}

# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

name   = "test-agent"
prefix = "test"

project_id = "my-project-id"
number     = "123456789012"

region = "europe-west1"

proxy_config = {
  ip_address = "10.0.0.100"
  port       = 443
}

dns_peering_configs = {
  "example.internal." = {}
}

network_attachment_id = "main/ar-ew1"

network_attachment_ids = {
  main = {
    ar-ew1 = "projects/my-net-project-id/regions/europe-west1/networkAttachments/ar-ew1"
  }
}

networking_config = {
  subnet = "main/europe-west1/main-default"
  vpc    = "$networks:main"
}

subnet_self_links = {
  main = {
    "europe-west1/main-default" = "projects/my-net-project-id/regions/europe-west1/subnetworks/main-default"
  }
}

vpc_self_links = {
  main = "https://www.googleapis.com/compute/v1/projects/my-net-project-id/global/networks/main-0"
}

service_accounts = {
  "prod-ar-0/iac-rw" = {
    email     = "iac-rw@my-project-id.iam.gserviceaccount.com"
    iam_email = "serviceAccount:iac-rw@my-project-id.iam.gserviceaccount.com"
    id        = "projects/my-project-id/serviceAccounts/iac-rw@my-project-id.iam.gserviceaccount.com"
  }
}

service_account_emails = {
  "service-01/iac-rw" = "prod-ar-0/iac-rw"
}

#!/bin/bash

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

# Shared auth-header helper sourced by local-exec Discovery Engine REST
# provisioners in ge-agent-platform/1-apps.
#
# Writes a mode-0600 curl config file with Authorization and
# X-Goog-User-Project headers so tokens never appear in process argv or logs.
#
# Token precedence:
#   1. GOOGLE_OAUTH_ACCESS_TOKEN (pre-minted bearer token)
#   2. REST_IMPERSONATE_SERVICE_ACCOUNT (var.rest_impersonate_service_account)
#   3. GOOGLE_IMPERSONATE_SERVICE_ACCOUNT
#   4. CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT
#   5. Ambient gcloud credentials (active account, then ADC)
#
# Quota project precedence:
#   GOOGLE_BILLING_PROJECT > CLOUDSDK_BILLING_QUOTA_PROJECT > fallback_project

write_rest_auth_headers() {
  local hdr_file="$1"
  local fallback_project="$2"
  local LC_ALL=C
  local bad_token_re impersonate_sa quota_project quota_re sa_re token

  impersonate_sa="${REST_IMPERSONATE_SERVICE_ACCOUNT:-${GOOGLE_IMPERSONATE_SERVICE_ACCOUNT:-${CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT:-}}}"
  sa_re='^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?@([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+gserviceaccount\.com$'
  quota_re='^[a-z0-9][a-z0-9.:-]*$'
  bad_token_re='[[:space:][:cntrl:]]'

  if [[ -n "${GOOGLE_OAUTH_ACCESS_TOKEN:-}" ]]; then
    token="$GOOGLE_OAUTH_ACCESS_TOKEN"
  elif [[ -n "$impersonate_sa" ]]; then
    if [[ ! "$impersonate_sa" =~ $sa_re ]]; then
      echo "Invalid impersonation service account email: $impersonate_sa" >&2
      return 1
    fi
    if ! token="$(gcloud auth print-access-token --impersonate-service-account="$impersonate_sa")"; then
      token="$(gcloud auth application-default print-access-token --impersonate-service-account="$impersonate_sa")" || return 1
    fi
  else
    token="$(gcloud auth print-access-token 2>/dev/null || gcloud auth application-default print-access-token)" || return 1
  fi

  if [[ -z "$token" || "$token" =~ $bad_token_re || "$token" == *'"'* || "$token" == *'\'* ]]; then
    echo "Invalid or empty Google Cloud OAuth access token." >&2
    return 1
  fi

  quota_project="${GOOGLE_BILLING_PROJECT:-${CLOUDSDK_BILLING_QUOTA_PROJECT:-$fallback_project}}"
  if [[ ! "$quota_project" =~ $quota_re ]]; then
    echo "Invalid Google Cloud quota project: $quota_project" >&2
    return 1
  fi

  chmod 600 "$hdr_file"
  printf 'header = "Authorization: Bearer %s"\nheader = "X-Goog-User-Project: %s"\n' \
    "$token" "$quota_project" > "$hdr_file"
}

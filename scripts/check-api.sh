#!/bin/sh
set -eu

export DATABASE_URL="${HMS_TEST_DATABASE_URL:?Set a disposable PostgreSQL database}"
export APP_ENV=development DEMO_ENABLED=true DEMO_PASSWORD=disposable-contract-test
export SIGNING_SECRET=hms-contract-test-key-00000000000000000000 PORT=18080
export PUBLIC_ORIGIN=http://127.0.0.1:18080 LOG_LEVEL=WARNING

uv run --project backend --locked python -m hms.db upgrade
uv run --project backend --locked python -m hms.db seed
uv run --project backend --locked python -m hms &
server=$!
trap 'kill "$server" 2>/dev/null || true' EXIT

base=http://127.0.0.1:18080
curl --retry 20 --retry-connrefused --retry-delay 1 --max-time 3 --fail --silent "$base/ready" > /dev/null
token=$(curl --fail --silent --show-error "$base/v1/auth/token" \
  -H 'Content-Type: application/json' \
  --data '{"email":"resident@hms.example","password":"disposable-contract-test"}' |
  python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
test -n "$token"
staff_paths='^/v1/(accounts/\{id\}/memberships|houses/\{id\}/accounts) -H "Authorization:Bearer $token" --mode positive \
  --phases examples,fuzzing \
  --checks not_a_server_error,status_code_conformance,content_type_conformance,response_schema_conformance \
  --max-examples 3 --generation-database none

uv run --project backend --locked schemathesis run openapi.yaml --url "$base" \
  --exclude-path-regex "$staff_paths" --include-method GET -H "Authorization:Bearer $token" --mode positive \
  --phases examples,fuzzing \
  --checks not_a_server_error,status_code_conformance,content_type_conformance,response_schema_conformance \
  --max-examples 3 --generation-database none

staff_token=$(curl --fail --silent --show-error "$base/v1/auth/token" \
  -H 'Content-Type: application/json' \
  --data '{"email":"representative@hms.example","password":"disposable-contract-test"}' |
  python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
test -n "$staff_token"
uv run --project backend --locked schemathesis run openapi.yaml --url "$base" \
  --include-path-regex "$staff_paths" --include-method GET \
  -H "Authorization:Bearer $staff_token" --mode positive --phases examples \
  --checks not_a_server_error,status_code_conformance,content_type_conformance,response_schema_conformance
